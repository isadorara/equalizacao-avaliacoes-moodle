"""
RESPONDENTES SINTETICOS
"""
import argparse
from contextlib import closing
import csv
from dataclasses import dataclass
from html.parser import HTMLParser
import math
import os
from pathlib import Path
import random
import shutil
import sys
import time
from dotenv import load_dotenv
import pandas as pd
import requests

try:
    import pymysql
except ImportError:
    sys.exit("Instale a dependência ausente: pip install pymysql")

load_dotenv()

MOODLE_URL = os.getenv("MOODLE_URL", "http://localhost:8080/webservice/rest/server.php")
TOKEN = os.environ["MOODLE_TOKEN"]
QUIZ_ID = int(os.getenv("QUIZ_ID", "2"))

CSV_QUESTOES = Path("dados/entrada/banco_questoes.csv")
CSV_RESPONDENTES_BASE = Path("dados/entrada/respondentes.csv")
DIR_DADOS = Path("dados/gerados")

DB = dict(
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "3307")),
    user=os.getenv("DB_USER", "moodleuser"),
    password=os.environ["DB_PASSWORD"],
    database=os.getenv("DB_NAME", "moodle"),
)
DB_PREFIX = "mdl_"

D = 1.0
SEED = 2026
ESPERA_BALANCEADOR = 0.25  # aguarda o balanceadors substituir as questões antes de ler os slots
LETRAS = "ABCDE"
NUM_ALTERNATIVAS = len(LETRAS)
CAMPOS_LOG = [
    "respondente", "theta", "id_tentativa", "slot", "id_moodle",
    "b", "p_acerto", "resposta", "gabarito", "acertou",
]

@dataclass(frozen=True)
class Questao:
    b: float
    a: float
    gabarito: str
    pos_correta: int


class _RadioParser(HTMLParser):
    """Extrai os valores dos inputs radio de uma questão na ordem do DOM"""

    def __init__(self, campo: str):
        super().__init__()
        self.campo = campo
        self.valores: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        if tag != "input":
            return
        atributos = dict(attrs)
        if atributos.get("type") == "radio" and atributos.get("name") == self.campo:
            valor = atributos.get("value", "")
            if valor.isdigit():
                self.valores.append(valor)


def _para_float(serie: pd.Series) -> pd.Series:
    return serie.astype(str).str.strip().str.replace(",", ".", regex=False).astype(float)

def carregar_questoes(caminho: Path) -> dict[int, Questao]:
    df = pd.read_csv(caminho, sep=";", encoding="utf-8-sig", dtype=str)
    df = df.dropna(subset=["id_moodle"])
    df["id_moodle"] = df["id_moodle"].astype(int)
    df["b_verdadeiro"] = _para_float(df["b_verdadeiro"])
    df["a_fixa"] = _para_float(df["a_fixa"])
    df["alternativa_correta"] = df["alternativa_correta"].str.strip().str.upper()

    questoes: dict[int, Questao] = {}
    for row in df.itertuples(index=False):
        if row.alternativa_correta not in LETRAS:
            raise ValueError(f"Gabarito inválido na Q{row.id_moodle}: {row.alternativa_correta}")
        questoes[row.id_moodle] = Questao(
            b=row.b_verdadeiro,
            a=row.a_fixa,
            gabarito=row.alternativa_correta,
            pos_correta=LETRAS.index(row.alternativa_correta),
        )
    return questoes


def carregar_respondentes(caminho: Path) -> pd.DataFrame:
    df = pd.read_csv(caminho, sep=";", encoding="utf-8-sig", dtype=str)
    if "id_tentativa_moodle" not in df.columns:
        df["id_tentativa_moodle"] = ""
    df["id_tentativa_moodle"] = df["id_tentativa_moodle"].fillna("")
    return df

def chamar_moodle(sessao: requests.Session, funcao: str, params: dict) -> dict:
    payload = {**params, "wstoken": TOKEN, "moodlewsrestformat": "json", "wsfunction": funcao}
    resp = sessao.post(MOODLE_URL, data=payload, timeout=60)
    resp.raise_for_status()
    dados = resp.json()
    if isinstance(dados, dict) and "exception" in dados:
        raise RuntimeError(f"{funcao}: {dados.get('errorcode')} - {dados.get('message')}")
    return dados

def listar_quizzes(course_id: int) -> None:
    with requests.Session() as sessao:
        dados = chamar_moodle(sessao, "mod_quiz_get_quizzes_by_courses", {"courseids[0]": course_id})
    for qz in dados["quizzes"]:
        print(f"quiz id={qz['id']} | cmid={qz['coursemodule']} | {qz['name']}")


def verificar_banco() -> None:
    # Falha caso o MariaDB esteja inacessível
    try:
        with closing(pymysql.connect(**DB)) as con, con.cursor() as cur:
            cur.execute(f"SELECT 1 FROM {DB_PREFIX}question_attempts LIMIT 1")
    except Exception as e:
        sys.exit(f"[!] Banco inacessível ({e}). Nenhuma tentativa foi aberta.")
    print("[✓] Banco acessível.")

def mapa_slot_questao(unique_id: int) -> dict[int, int]:
    # API REST do Moodle não informa qual questão do banco foi sorteada em cada slot
    query = f"SELECT slot, questionid FROM {DB_PREFIX}question_attempts WHERE questionusageid = %s"
    with closing(pymysql.connect(**DB)) as con, con.cursor() as cur:
        cur.execute(query, (unique_id,))
        return {int(slot): int(qid) for slot, qid in cur.fetchall()}

def coletar_slots(sessao: requests.Session, attempt_id: int) -> dict[int, dict]:
    slots: dict[int, dict] = {}
    pagina = 0
    while pagina != -1:
        dados = chamar_moodle(sessao, "mod_quiz_get_attempt_data", {"attemptid": attempt_id, "page": pagina})
        for q in dados["questions"]:
            slots[int(q["slot"])] = q
        pagina = int(dados.get("nextpage", -1))
    return slots

def extrair_opcoes(html: str, campo: str) -> list[str]:
    parser = _RadioParser(campo)
    parser.feed(html)
    return parser.valores

def prob_acerto(theta: float, b: float, a: float) -> float:
    # Evita overflow numérico em exp(-z) para valores extremos de (theta - b)
    z = D * a * (theta - b)
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    ez = math.exp(z)
    return ez / (1.0 + ez)

def sortear_alternativa(theta: float, q: Questao) -> tuple[int, float, bool]:
    p = prob_acerto(theta, q.b, q.a)
    if random.random() <= p:
        return q.pos_correta, p, True
    erradas = [i for i in range(NUM_ALTERNATIVAS) if i != q.pos_correta]
    return random.choice(erradas), p, False

def registrar_respostas(caminho: Path, linhas: list[dict]) -> None:
    escrever_cabecalho = not caminho.exists() or caminho.stat().st_size == 0
    with caminho.open("a", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CAMPOS_LOG, delimiter=";")
        if escrever_cabecalho:
            writer.writeheader()
        writer.writerows(linhas)

def executar_simulacao(cenario: str, limite: int) -> None:
    random.seed(SEED)
    verificar_banco()

    pasta_saida = DIR_DADOS / cenario
    pasta_saida.mkdir(parents=True, exist_ok=True)
    csv_respondentes = pasta_saida / "respondentes.csv"
    csv_respostas = pasta_saida / "respostas_simuladas.csv"
    if not csv_respondentes.exists():
        shutil.copyfile(CSV_RESPONDENTES_BASE, csv_respondentes)
    espera = ESPERA_BALANCEADOR if cenario == "balanceado" else 0.0

    questoes = carregar_questoes(CSV_QUESTOES)
    resp = carregar_respondentes(csv_respondentes)
    feitos = 0

    with requests.Session() as sessao:
        for idx, row in resp.iterrows():
            # Pula respondentes já finalizados
            if row["id_tentativa_moodle"].strip() not in ("", "nan"):
                continue
            if limite and feitos >= limite:
                break

            rid = row["respondente"].strip()
            theta = float(row["habilidade_respondente"].replace(",", "."))
            feitos += 1
            print(f"\n[+] {rid} (θ={theta:+.2f})  {idx + 1}/{len(resp)}")

            attempt_id = None
            try:
                inicio = chamar_moodle(sessao, "mod_quiz_start_attempt", {"quizid": QUIZ_ID})
                attempt_id = inicio["attempt"]["id"]
                unique_id = inicio["attempt"]["uniqueid"]
                if espera > 0:
                    time.sleep(espera)
                slots = coletar_slots(sessao, attempt_id)
                slot2q = mapa_slot_questao(unique_id)
            except Exception as e:
                print(f"[-] Falha em {rid}: {e}")
                if attempt_id:
                    sys.exit(f"[!] Tentativa {attempt_id} ficou aberta no Moodle. Exclua-a antes de continuar.")
                if any(erro in str(e) for erro in ("attemptstillinprogress", "accessexception", "invalidtoken")):
                    sys.exit("[!] Erro bloqueante no Moodle; execução interrompida.")
                continue

            payload = {"attemptid": attempt_id, "finishattempt": 1}
            linhas_tentativa: list[dict] = []
            k = 0

            for slot, q_html in sorted(slots.items()):
                id_q = slot2q.get(slot)
                questao = questoes.get(id_q)
                if questao is None:
                    print(f"[!] slot {slot}: questão {id_q} ausente na planilha - ignorada")
                    continue

                campo = f"q{unique_id}:{slot}_answer"
                valores = extrair_opcoes(q_html["html"], campo)
                if len(valores) != NUM_ALTERNATIVAS:
                    print(f"[!] slot {slot} (Q{id_q}): esperadas {NUM_ALTERNATIVAS} opções, encontradas {len(valores)}")
                    continue

                pos, p, acertou = sortear_alternativa(theta, questao)
                payload[f"data[{k}][name]"] = campo
                payload[f"data[{k}][value]"] = valores[pos]
                payload[f"data[{k + 1}][name]"] = f"q{unique_id}:{slot}_:sequencecheck"
                payload[f"data[{k + 1}][value]"] = q_html.get("sequencecheck", 1)
                k += 2

                linhas_tentativa.append({
                    "respondente": rid,
                    "theta": theta,
                    "id_tentativa": attempt_id,
                    "slot": slot,
                    "id_moodle": id_q,
                    "b": questao.b,
                    "p_acerto": round(p, 4),
                    "resposta": LETRAS[pos],
                    "gabarito": questao.gabarito,
                    "acertou": int(acertou),
                })
                print(f"    slot {slot:>2} Q{id_q}: b={questao.b:+.2f} P={p:.2f} -> {'ACERTO' if acertou else 'ERRO '} ({LETRAS[pos]})")

            fim = chamar_moodle(sessao, "mod_quiz_process_attempt", payload)
            print(f"[✓] tentativa {attempt_id}: estado = {fim.get('state')}")

            resp.at[idx, "id_tentativa_moodle"] = str(attempt_id)
            resp.to_csv(csv_respondentes, sep=";", index=False, encoding="utf-8-sig")
            registrar_respostas(csv_respostas, linhas_tentativa)

    print("\n[✓] Concluído.")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cenario", choices=["baseline", "balanceado"], default="baseline")
    ap.add_argument("--quizzes", type=int, help="lista quizzes de um curso (id do curso)")
    ap.add_argument("--teste", type=int, default=0, help="roda só N respondentes")
    args = ap.parse_args()
    if args.quizzes:
        listar_quizzes(args.quizzes)
    else:
        executar_simulacao(args.cenario, args.teste)