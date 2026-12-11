from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import seaborn as sns

sns.set_theme(style="whitegrid", context="paper")
plt.rcParams.update({
    "figure.dpi": 300,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
    "font.size": 9.5,
    "axes.labelsize": 9.5,
    "xtick.labelsize": 8.5,
    "ytick.labelsize": 8.5,
    "legend.fontsize": 7.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
})

def cci(theta, a=1.0, b=0.0, c=0.0, D=1.7):
    return c + (1.0 - c) / (1.0 + np.exp(-D * a * (theta - b)))

saida = Path("resultados")
saida.mkdir(parents=True, exist_ok=True)

theta = np.linspace(-3.5, 3.5, 400)
cores = sns.color_palette("cividis", 3)
fmt = lambda casas=1: FuncFormatter(lambda x, _: f"{x:.{casas}f}".replace(".", ","))

fig, axes = plt.subplots(1, 2, figsize=(6.3, 3.1))

for (b_val, rotulo, estilo), cor in zip([
    (-1.5, "b = −1,5 (fácil)", "-"),
    (0.0,  "b = 0,0 (médio)", "--"),
    (1.5,  "b = +1,5 (difícil)", "-."),
], cores):
    axes[0].plot(theta, cci(theta, a=1.0, b=b_val, c=0.0), label=rotulo,
                 color=cor, linestyle=estilo, linewidth=1.6)
    axes[0].plot(b_val, 0.5, marker="o", color=cor, markersize=4.5)

axes[0].axhline(0.5, color="#7c7b78", linestyle=":", linewidth=1.0)
axes[0].set(xlim=(-3.5, 3.5), ylim=(-0.02, 1.04),
            xlabel="Proficiência (θ)", ylabel="Probabilidade de acerto P(θ)")
axes[0].set_title("(a)", loc="left", fontweight="bold")
axes[0].xaxis.set_major_formatter(fmt(1))
axes[0].yaxis.set_major_formatter(fmt(1))
axes[0].legend(frameon=True, loc="upper left")

for (a_val, b_val, c_val, rotulo, estilo), cor in zip([
    (1.0, 0.0, 0.0,  "ML1 (a=1,0; c=0,0)", "-"),
    (2.0, 0.0, 0.0,  "ML2 (a=2,0; c=0,0)", "--"),
    (1.0, 0.0, 0.20, "ML3 (a=1,0; c=0,2)", "-."),
], cores):
    axes[1].plot(theta, cci(theta, a=a_val, b=b_val, c=c_val), label=rotulo,
                 color=cor, linestyle=estilo, linewidth=1.6)
    axes[1].plot(0.0, (1.0 + c_val) / 2.0, marker="o", color=cor, markersize=4.5)

axes[1].axvline(0.0, color="#7c7b78", linestyle=":", linewidth=1.0)
axes[1].set(xlim=(-3.5, 3.5), ylim=(-0.02, 1.04),
            xlabel="Proficiência (θ)", ylabel="Probabilidade de acerto P(θ)")
axes[1].set_title("(b)", loc="left", fontweight="bold")
axes[1].xaxis.set_major_formatter(fmt(1))
axes[1].yaxis.set_major_formatter(fmt(1))
axes[1].legend(frameon=True, loc="upper left")

fig.tight_layout()
fig.savefig(saida / "fig_cci.png")
fig.savefig(saida / "fig_cci.pdf")
plt.close(fig)