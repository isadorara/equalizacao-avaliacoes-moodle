"""
BALANCEADOR DE QUIZ
"""
import argparse
import csv
import json
import math
import os
import random
import re
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path

import pymysql
from dotenv import load_dotenv

load_dotenv()

DB = dict(
    host=os.getenv("DB_HOST", "127.0.0.1"),
    port=int(os.getenv("DB_PORT", "3307")),
    user=os.getenv("DB_USER", "moodleuser"),
    password=os.environ["DB_PASSWORD"],
    database=os.getenv("DB_NAME", "moodle"),
    autocommit=True,
)
DB_PREFIX = "mdl_"
ARQUIVO_CALIBRACAO = Path("dados/entrada/calibracao_questoes.json")

B_ALVO = 0.00
TOLERANCIA_B = 0.02
MAX_TROCAS = 250
INTERVALO_POLLING = 0.02  # 20 ms entre verificações de novas tentativas
NUM_ALTERNATIVAS = 5


@dataclass(frozen=True)
class Questao:
    id_moodle: int
    b: float
    answer_ids: tuple[int, ...]
    embaralhar: bool
    question_summary: str
    right_answer: str


def _limpar_html(texto: str) -> str:
    return re.sub(r"<[^>]+>", "", texto).strip()


def calibrar_parametros(caminho_csv: Path | None = None) -> dict[str, dict]:
    """Calcula e salva b_i por questão, a partir do CSV baseline ou, sem CSV, do histórico do Moodle."""
    if caminho_csv:
        historico = defaultdict(lambda: [0, 0])  # qid -> [acertos, total]
        with caminho_csv.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f, delimiter=";"):
                h = historico[int(row["id_moodle"])]
                h[0] += int(float(row["acertou"]) >= 0.99)
                h[1] += 1
        origem = f"CSV ({caminho_csv})"
    else:
        with closing(pymysql.connect(**DB)) as con, con.cursor() as cur:
            cur.execute(
                f"""
                SELECT sub.questionid,
                       SUM(CASE WHEN sub.nota >= 0.99 THEN 1 ELSE 0 END) AS acertos,
                       COUNT(*) AS total
                FROM (
                    SELECT qa.id, qa.questionid, MAX(qas.fraction) AS nota
                    FROM {DB_PREFIX}question_attempts qa
                    JOIN {DB_PREFIX}question_attempt_steps qas
                      ON qas.questionattemptid = qa.id
                    WHERE qas.fraction IS NOT NULL
                    GROUP BY qa.id, qa.questionid
                ) sub
                GROUP BY sub.questionid
                """
            )
            historico = {qid: (int(ac), tot) for qid, ac, tot in cur.fetchall()}
        origem = "MariaDB"

    if not historico:
        sys.exit("[!] Nenhum histórico para calibração. "
                 "Use --calibrar --csv dados/gerados/baseline/respostas_simuladas.csv se o banco foi limpo.")

    # -logit((a+1)/(t+2)) == ln((t-a+1)/(a+1))
    calibracao = {
        str(qid): {"acertos": a, "total": t, "taxa_acerto": round(a / t, 4),
                   "b": round(math.log((t - a + 1) / (a + 1)), 6)}
        for qid, (a, t) in sorted(historico.items())
    }
    ARQUIVO_CALIBRACAO.parent.mkdir(parents=True, exist_ok=True)
    ARQUIVO_CALIBRACAO.write_text(json.dumps(calibracao, indent=2, ensure_ascii=False), encoding="utf-8")
    bs = [v["b"] for v in calibracao.values()]
    print(f"[✓] Calibração via {origem}: {len(calibracao)} questões em '{ARQUIVO_CALIBRACAO}'. "
          f"b ∈ [{min(bs):+.4f}, {max(bs):+.4f}]")
    return calibracao


def carregar_estrutura_e_banco(quiz_id: int) -> tuple[dict[int, int], dict[int, list[Questao]]]:
    """Lê slots/categorias do quiz e as questões calibradas (última versão 'ready') de cada categoria."""
    if ARQUIVO_CALIBRACAO.exists():
        calibracao = json.loads(ARQUIVO_CALIBRACAO.read_text(encoding="utf-8"))
    else:
        print(f"[*] '{ARQUIVO_CALIBRACAO}' não encontrado. Calibrando pelo banco...")
        calibracao = calibrar_parametros()
    if all(abs(v["b"]) < 1e-6 for v in calibracao.values()):  # cobre dict vazio
        sys.exit("[!] Calibração inválida (todos os b zerados). "
                 "Rode: python src/balanceador_quiz.py --calibrar --csv dados/gerados/baseline/respostas_simuladas.csv")

    banco: dict[int, list[Questao]] = {}
    sem_b = 0
    with closing(pymysql.connect(**DB)) as con, con.cursor() as cur:
        cur.execute(
            f"""
            SELECT qs.slot, qsr.filtercondition
            FROM {DB_PREFIX}quiz_slots qs
            JOIN {DB_PREFIX}question_set_references qsr
              ON qsr.itemid = qs.id
             AND qsr.component = 'mod_quiz'
             AND qsr.questionarea = 'slot'
            WHERE qs.quizid = %s
            ORDER BY qs.slot
            """,
            (quiz_id,),
        )
        slot_para_categoria = {
            slot: int(json.loads(filtro)["filter"]["category"]["values"][0])
            for slot, filtro in cur.fetchall()
        }
        if not slot_para_categoria:
            sys.exit(f"[!] Nenhum slot aleatório encontrado para o quiz {quiz_id}.")

        for cat_id in set(slot_para_categoria.values()):
            # Uma consulta por categoria; só a versão mais recente 'ready' de cada entrada.
            cur.execute(
                f"""
                SELECT q.id, q.questiontext, mo.shuffleanswers, a.id, a.answer, a.fraction
                FROM {DB_PREFIX}question_bank_entries qbe
                JOIN {DB_PREFIX}question_versions qv ON qv.questionbankentryid = qbe.id
                JOIN {DB_PREFIX}question q ON q.id = qv.questionid
                JOIN {DB_PREFIX}qtype_multichoice_options mo ON mo.questionid = q.id
                JOIN {DB_PREFIX}question_answers a ON a.question = q.id
                WHERE qbe.questioncategoryid = %s
                  AND qv.version = (SELECT MAX(v.version) FROM {DB_PREFIX}question_versions v
                                    WHERE v.questionbankentryid = qbe.id AND v.status = 'ready')
                ORDER BY q.id, a.id
                """,
                (cat_id,),
            )
            banco[cat_id] = []
            for (qid, texto, embaralhar), alts in groupby(cur.fetchall(), key=lambda r: r[:3]):
                alts = list(alts)
                correta = next((r[4] for r in alts if float(r[5]) >= 0.99), None)
                if len(alts) != NUM_ALTERNATIVAS or correta is None:
                    continue
                if str(qid) not in calibracao:
                    sem_b += 1
                    continue
                banco[cat_id].append(Questao(
                    id_moodle=qid,
                    b=calibracao[str(qid)]["b"],
                    answer_ids=tuple(r[3] for r in alts),
                    embaralhar=bool(embaralhar),
                    question_summary=_limpar_html(texto),
                    right_answer=_limpar_html(correta),
                ))

    if sem_b:
        print(f"[!] {sem_b} questões sem calibração foram excluídas do banco.")
    for cat_id, n in Counter(slot_para_categoria.values()).items():
        if len(banco[cat_id]) < n:
            sys.exit(f"[!] Categoria {cat_id}: {len(banco[cat_id])} questões utilizáveis para {n} slots.")
    return slot_para_categoria, banco


def _sortear(opcoes: list[Questao], exposicao: Counter) -> Questao:
    return random.choices(opcoes, [1 / (1 + exposicao[q.id_moodle]) for q in opcoes])[0]


def selecionar_prova_balanceada(
    slot_para_categoria: dict[int, int],
    banco_por_categoria: dict[int, list[Questao]],
    exposicao: Counter,
) -> dict[int, Questao]:
    # Sorteia uma questão por slot (peso inverso à exposição)
    n = len(slot_para_categoria)
    tol = TOLERANCIA_B * n  # tolerância na escala da soma de b
    prova: dict[int, Questao] = {}
    usados: set[int] = set()
    for slot, cat_id in slot_para_categoria.items():
        q = _sortear([q for q in banco_por_categoria[cat_id] if q.id_moodle not in usados], exposicao)
        prova[slot] = q
        usados.add(q.id_moodle)

    slots = list(prova)
    desvio = sum(q.b for q in prova.values()) - B_ALVO * n
    for _ in range(MAX_TROCAS):
        if abs(desvio) <= tol:
            break
        slot = random.choice(slots)
        atual = prova[slot]
        livres = [q for q in banco_por_categoria[slot_para_categoria[slot]] if q.id_moodle not in usados]

        def erro(q):
            return abs(desvio + q.b - atual.b)

        boas = [q for q in livres if erro(q) <= tol]
        novo = _sortear(boas, exposicao) if boas else min(livres, key=erro, default=None)
        if novo is not None and erro(novo) < abs(desvio):
            usados.remove(atual.id_moodle)
            usados.add(novo.id_moodle)
            prova[slot] = novo
            desvio += novo.b - atual.b
    return prova


def listar_tentativas_virgens(con, quiz_id: int, desde: int, processadas: set[int]) -> list[tuple[int, int, int]]:
    # Tentativas 'inprogress' iniciadas
    with con.cursor() as cur:
        cur.execute(
            f"""
            SELECT qa_quiz.id, qa_quiz.attempt, qa_quiz.uniqueid
            FROM {DB_PREFIX}quiz_attempts qa_quiz
            JOIN {DB_PREFIX}question_attempts qa
              ON qa.questionusageid = qa_quiz.uniqueid
            JOIN {DB_PREFIX}question_attempt_steps qas
              ON qas.questionattemptid = qa.id
            WHERE qa_quiz.quiz = %s
              AND qa_quiz.state = 'inprogress'
              AND qa_quiz.preview = 0
              AND qa_quiz.timestart >= %s
            GROUP BY qa_quiz.id, qa_quiz.attempt, qa_quiz.uniqueid
            HAVING MAX(qas.sequencenumber) = 0
            """,
            (quiz_id, desde),
        )
        return [r for r in cur.fetchall() if r[0] not in processadas]


def aplicar_prova_no_banco(con, unique_id: int, prova: dict[int, Questao]) -> None:
    # Troca as questões da tentativa e grava uma ordem de alternativas válida para cada nova questão
    con.begin()
    try:
        with con.cursor() as cur:
            cur.execute(
                f"SELECT slot, id FROM {DB_PREFIX}question_attempts WHERE questionusageid = %s",
                (unique_id,),
            )
            qa_por_slot = dict(cur.fetchall())
            for slot, q in prova.items():
                qa_id = qa_por_slot[slot]
                cur.execute(
                    f"""
                    UPDATE {DB_PREFIX}question_attempts
                    SET questionid = %s, questionsummary = %s, rightanswer = %s
                    WHERE id = %s
                    """,
                    (q.id_moodle, q.question_summary, q.right_answer, qa_id),
                )
                ordem = list(q.answer_ids)
                if q.embaralhar:
                    random.shuffle(ordem)
                cur.execute(
                    f"""
                    UPDATE {DB_PREFIX}question_attempt_step_data qasd
                    JOIN {DB_PREFIX}question_attempt_steps qas
                      ON qas.id = qasd.attemptstepid
                    SET qasd.value = %s
                    WHERE qas.questionattemptid = %s
                      AND qas.sequencenumber = 0
                      AND qasd.name = '_order'
                    """,
                    (",".join(map(str, ordem)), qa_id),
                )
        con.commit()
    except Exception:
        con.rollback()
        raise


def executar_servico(quiz_id: int) -> None:
    slot_para_categoria, banco = carregar_estrutura_e_banco(quiz_id)
    print(f"[✓] Quiz {quiz_id}: {len(slot_para_categoria)} slots | "
          f"{sum(map(len, banco.values()))} questões calibradas.")
    print(f"[*] Aguardando novas tentativas (b_alvo={B_ALVO:+.2f} ± {TOLERANCIA_B:.2f})... Ctrl+C para encerrar.\n")

    processadas: set[int] = set()
    exposicao: Counter = Counter()
    desde = int(time.time())  # ignora tentativas anteriores à partida do serviço

    with closing(pymysql.connect(**DB)) as con:
        try:
            while True:
                try:
                    con.ping(reconnect=True)
                    for aid, num, uid in listar_tentativas_virgens(con, quiz_id, desde, processadas):
                        processadas.add(aid)
                        prova = selecionar_prova_balanceada(slot_para_categoria, banco, exposicao)
                        aplicar_prova_no_banco(con, uid, prova)
                        exposicao.update(q.id_moodle for q in prova.values())
                        b_medio = sum(q.b for q in prova.values()) / len(prova)
                        aviso = "" if abs(b_medio - B_ALVO) <= TOLERANCIA_B else " [FORA DA TOLERÂNCIA]"
                        print(f"[✓] Tentativa id={aid} (#{num}) balanceada | b_medio={b_medio:+.4f}{aviso} | "
                              f"Qs={[q.id_moodle for q in prova.values()]}")
                except (pymysql.MySQLError, KeyError) as e:
                    print(f"[!] Erro: {e!r}")
                    time.sleep(1)
                time.sleep(INTERVALO_POLLING)
        except KeyboardInterrupt:
            print(f"\n[!] Serviço encerrado. Tentativas processadas: {len(processadas)}.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Balanceador dinâmico de provas (Moodle)")
    ap.add_argument("--quiz", type=int, default=int(os.getenv("QUIZ_ID", "2")), help="ID da instância do quiz no Moodle")
    ap.add_argument("--calibrar", action="store_true", help="apenas calibra e salva os b_i (não inicia o serviço)")
    ap.add_argument("--csv", type=Path, help="CSV de respostas baseline (usado com --calibrar)")
    args = ap.parse_args()

    if args.calibrar:
        calibrar_parametros(args.csv)
    else:
        executar_servico(args.quiz)