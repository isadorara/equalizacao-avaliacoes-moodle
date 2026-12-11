"""
EXTRAIR DADOS
"""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

CENARIO = "balanceado" # balanceado OU baseline
CSV_ENTRADA = Path(f"dados/gerados/{CENARIO}/respostas_simuladas.csv")
CSV_TENTATIVAS = Path(f"dados/gerados/{CENARIO}/analise_tentativas.csv")
CSV_QUESTOES = Path(f"dados/gerados/{CENARIO}/analise_questoes.csv")

NIVEIS_DIFICULDADE = ["Muito fácil", "Fácil", "Média", "Difícil", "Muito difícil"]

def _para_float(serie: pd.Series) -> pd.Series:
    return serie.astype(str).str.strip().str.replace(",", ".", regex=False).astype(float)

def carregar_respostas(caminho: Path) -> pd.DataFrame:
    if not caminho.exists():
        sys.exit(f"[!] Arquivo não encontrado: {caminho}")

    df = pd.read_csv(caminho, sep=";", encoding="utf-8-sig", dtype=str)
    for col in ("theta", "b", "p_acerto"):
        df[col] = _para_float(df[col])
    for col in ("id_tentativa", "slot", "id_moodle", "acertou"):
        df[col] = df[col].astype(int)
    return df

def _classificar_dificuldade(b_medio: pd.Series) -> tuple[pd.Series, pd.Series]:
    # Faixas baseadas no desvio em relação à dificuldade média do conjunto de provas
    media = b_medio.mean()
    desvio = b_medio.std(ddof=1)
    if pd.isna(desvio) or desvio == 0:
        niveis = pd.Series(["Média"] * len(b_medio), index=b_medio.index)
        ordens = pd.Series([3] * len(b_medio), index=b_medio.index)
        return niveis, ordens

    z = (b_medio - media) / desvio
    cortes = [-np.inf, -1.5, -0.5, 0.5, 1.5, np.inf]
    niveis = pd.cut(z, bins=cortes, labels=NIVEIS_DIFICULDADE).astype(str)
    ordens = pd.cut(z, bins=cortes, labels=[1, 2, 3, 4, 5]).astype(int)
    return niveis, ordens

def analisar_tentativas(df: pd.DataFrame) -> pd.DataFrame:
    dados = df.copy()
    # Probabilidade teórica de acerto para um aluno de proficiência mediana (theta = 0, D = 1, a = 1)
    dados["p_theta0"] = 1.0 / (1.0 + np.exp(dados["b"]))

    tentativas = (
        dados.groupby(["id_tentativa", "respondente"], as_index=False)
        .agg(
            theta=("theta", "first"),
            qtd_questoes=("slot", "count"),
            acertos=("acertou", "sum"),
            nota_observada=("acertou", "mean"),
            nota_esperada=("p_acerto", "mean"),
            nota_esperada_theta0=("p_theta0", "mean"),
            b_medio=("b", "mean"),
            b_desvio=("b", "std"),
            b_min=("b", "min"),
            b_max=("b", "max"),
        )
        .sort_values("id_tentativa")
    )

    tentativas["b_desvio"] = tentativas["b_desvio"].fillna(0.0)
    tentativas["dif_capacidade_prova"] = tentativas["theta"] - tentativas["b_medio"]
    tentativas["vies_sorteio"] = (
        tentativas["nota_esperada_theta0"] - tentativas["nota_esperada_theta0"].mean()
    )
    tentativas["nivel_dificuldade_prova"], tentativas["ordem_dificuldade"] = (
        _classificar_dificuldade(tentativas["b_medio"])
    )

    colunas_arredondar = [
        "nota_observada", "nota_esperada", "nota_esperada_theta0",
        "b_medio", "b_desvio", "b_min", "b_max",
        "dif_capacidade_prova", "vies_sorteio",
    ]
    tentativas[colunas_arredondar] = tentativas[colunas_arredondar].round(4)
    return tentativas

def _correlacao_ponto_bisserial(base: pd.DataFrame) -> pd.Series:
    # Mede a discriminação empírica (TCT) entre acerto no item (0/1) e nota final da prova
    resultado = {}
    for id_moodle, grupo in base.groupby("id_moodle"):
        if grupo["acertou"].nunique() > 1 and grupo["nota_observada"].nunique() > 1:
            resultado[id_moodle] = grupo["acertou"].corr(grupo["nota_observada"])
        else:
            resultado[id_moodle] = np.nan
    return pd.Series(resultado, name="correlacao_ponto_bisserial")

def analisar_questoes(df: pd.DataFrame, tentativas: pd.DataFrame) -> pd.DataFrame:
    base = df.merge(
        tentativas[["id_tentativa", "nota_observada"]],
        on="id_tentativa",
        how="left",
    )

    questoes = (
        base.groupby("id_moodle", as_index=False)
        .agg(
            b=("b", "first"),
            aplicacoes=("acertou", "count"),
            acertos=("acertou", "sum"),
            taxa_acerto=("acertou", "mean"),
            p_acerto_medio_esperado=("p_acerto", "mean"),
        )
        .sort_values("id_moodle")
    )
    questoes["taxa_exposicao"] = questoes["aplicacoes"] / len(tentativas)
    questoes = questoes.merge(
        _correlacao_ponto_bisserial(base),
        left_on="id_moodle",
        right_index=True,
        how="left",
    )
    colunas_arredondar = [
        "taxa_acerto", "p_acerto_medio_esperado",
        "taxa_exposicao", "correlacao_ponto_bisserial",
    ]
    questoes[colunas_arredondar] = questoes[colunas_arredondar].round(4)
    return questoes

def main() -> None:
    df = carregar_respostas(CSV_ENTRADA)
    tentativas = analisar_tentativas(df)
    questoes = analisar_questoes(df, tentativas)

    tentativas.to_csv(CSV_TENTATIVAS, sep=";", index=False, encoding="utf-8-sig")
    questoes.to_csv(CSV_QUESTOES, sep=";", index=False, encoding="utf-8-sig")

    print(f"[✓] {CSV_TENTATIVAS} gerado ({len(tentativas)} provas).")
    print(f"[✓] {CSV_QUESTOES} gerado ({len(questoes)} questões).")

if __name__ == "__main__":
    main()