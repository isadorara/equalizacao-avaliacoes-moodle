"""
GERAR GRAFICOS
"""
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import seaborn as sns

CENARIO = "baseline" # balanceado OU baseline

sns.set_theme(style="whitegrid", context="paper")
plt.rcParams.update({
    "figure.dpi": 300,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
    "font.size": 9.5,
    "axes.labelsize": 9.5,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 8.0,
    "legend.title_fontsize": 8.5,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

saida = Path(f"resultados/{CENARIO}")
saida.mkdir(parents=True, exist_ok=True)

t = pd.read_csv(f"dados/gerados/{CENARIO}/analise_tentativas.csv", sep=";", encoding="utf-8-sig")
q = pd.read_csv(f"dados/gerados/{CENARIO}/analise_questoes.csv", sep=";", encoding="utf-8-sig")

ordem = ["Muito fácil", "Fácil", "Média", "Difícil", "Muito difícil"]
cores = sns.color_palette("cividis", len(ordem))
paleta = dict(zip(ordem, cores))
t["nivel_dificuldade_prova"] = pd.Categorical(t["nivel_dificuldade_prova"], categories=ordem, ordered=True)

fmt = lambda casas=2: FuncFormatter(lambda x, _: f"{x:.{casas}f}".replace(".", ","))
salvar = lambda fig, nome: (fig.savefig(saida / f"{nome}.png"), fig.savefig(saida / f"{nome}.pdf"), plt.close(fig))

# Figura 1: Dispersão (proficiência x nota observada) por nível da prova
fig, ax = plt.subplots(figsize=(6.3, 3.8))
for nivel in ordem:
    g = t[t["nivel_dificuldade_prova"] == nivel]
    if not g.empty:
        ax.scatter(g["theta"], g["nota_observada"], label=f"{nivel} (n={len(g)})",
                   color=paleta[nivel], alpha=0.65, s=22, edgecolors="none")
ax.set(xlim=(-3.5, 3.8), ylim=(-0.05, 1.05), xlabel="Proficiência (θ)", ylabel="Nota observada")
ax.xaxis.set_major_formatter(fmt(1))
ax.yaxis.set_major_formatter(fmt(1))
ax.legend(title="Nível da prova", frameon=True, loc="upper left")
salvar(fig, "fig1_dispersao")

# Figura 2: Distribuição da dificuldade média e da nota esperada para θ = 0
fig, axes = plt.subplots(1, 2, figsize=(6.3, 3.0))

sns.histplot(t["b_medio"], kde=True, color="#264b6e", ax=axes[0], bins=22, binrange=(-1.0, 0.7))
axes[0].set(xlim=(-1.0, 0.7), ylim=(0, 340), xlabel="Dificuldade média da prova (b̄)", ylabel="Frequência")
axes[0].set_title("(a)", loc="left", fontweight="bold")
axes[0].xaxis.set_major_formatter(fmt(2))

sns.histplot(t["nota_esperada_theta0"], kde=True, color="#7c7b78", ax=axes[1], bins=22, binrange=(0.35, 0.70))
axes[1].set(xlim=(0.35, 0.70), ylim=(0, 340), xlabel="Nota esperada para θ = 0", ylabel="Frequência")
axes[1].set_title("(b)", loc="left", fontweight="bold")
axes[1].xaxis.set_major_formatter(fmt(2))

fig.tight_layout()
salvar(fig, "fig2_distribuicoes")

# Figura 3: Nota média observada e boxplot por nível de dificuldade
fig, axes = plt.subplots(1, 2, figsize=(6.3, 3.1))
medias_nivel = t.groupby("nivel_dificuldade_prova", observed=False)["nota_observada"].mean().reindex(ordem)

axes[0].bar(medias_nivel.index, medias_nivel.values, color=cores, width=0.65)
axes[0].set(ylim=(0, 0.70), xlabel="Nível de dificuldade da prova", ylabel="Nota observada média")
axes[0].set_title("(a)", loc="left", fontweight="bold")
axes[0].yaxis.set_major_formatter(fmt(2))
axes[0].tick_params(axis="x", rotation=20)

sns.boxplot(data=t, x="nivel_dificuldade_prova", y="nota_observada", palette=paleta, ax=axes[1], width=0.55)
axes[1].set(ylim=(-0.05, 1.05), xlabel="Nível de dificuldade da prova", ylabel="Nota observada")
axes[1].set_title("(b)", loc="left", fontweight="bold")
axes[1].yaxis.set_major_formatter(fmt(1))
axes[1].tick_params(axis="x", rotation=20)

fig.tight_layout()
salvar(fig, "fig3_nota_por_nivel")

# Figura 4: Dificuldade da questão (b) vs. proporção de acertos
fig, ax = plt.subplots(figsize=(6.3, 3.8))
q_ord = q.sort_values("b")
ax.plot(q_ord["b"], q_ord["taxa_acerto"], marker="o", linestyle="-", color="#00224e",
        alpha=0.85, markersize=4, linewidth=1.1, label="Empírica")
ax.plot(q_ord["b"], q_ord["p_acerto_medio_esperado"], marker="^", linestyle="--", color="#a69d75",
        alpha=0.9, markersize=4.5, linewidth=1.2, label="Esperada")
ax.set(xlim=(-2.25, 1.75), ylim=(0.15, 0.95), xlabel="Dificuldade da questão (b)", ylabel="Proporção de acertos")
ax.xaxis.set_major_formatter(fmt(1))
ax.yaxis.set_major_formatter(fmt(1))
ax.legend(frameon=True)
salvar(fig, "fig4_questoes")

print("Figuras geradas com sucesso.")