"""Построение визуализаций по результатам анализа реальных LTE-данных."""

from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd


def main():
    """Загружает результаты анализа и сохраняет три графика."""

    report_dir = Path(__file__).parent / "reports" / "real_data"

    sectors = pd.read_csv(
        report_dir / "sector_correlations.csv",
        decimal=",",
    )
    weekly = pd.read_csv(
        report_dir / "weekly_correlations.csv",
        decimal=",",
    )
    network = pd.read_csv(
        report_dir / "network_summary.csv",
        decimal=",",
    )

    sectors["PartialCorrelation"] = pd.to_numeric(
        sectors["PartialCorrelation"]
    )
    weekly["PartialCorrelation"] = pd.to_numeric(
        weekly["PartialCorrelation"]
    )

    # График 1. Распределение корреляций по секторам.
    fig, ax = plt.subplots(figsize=(10, 6))

    rank1 = sectors[
        sectors["CQI"] == "4G CQI rank 1"
    ]["PartialCorrelation"]

    rank2 = sectors[
        sectors["CQI"] == "4G CQI rank 2"
    ]["PartialCorrelation"]

    ax.boxplot(
        [rank1, rank2],
        tick_labels=["CQI rank 1", "CQI rank 2"],
        showmeans=True,
    )
    ax.axhline(0, linestyle="--", linewidth=1)
    ax.set_title("Распределение частных корреляций по 73 секторам")
    ax.set_ylabel("Partial correlation")
    ax.set_xlabel("Показатель CQI")
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()
    fig.savefig(report_dir / "correlation_distribution.png", dpi=300)
    plt.close(fig)

    # График 2. Сравнение выбранных секторов с медианой сети.
    selected = sectors[
        (
            (sectors["Station"] == "Site 182")
            & (sectors["Sector"].astype(str) == "3")
        )
        | (
            (sectors["Station"] == "Site 2")
            & (sectors["Sector"].astype(str) == "1")
        )
    ]

    comparison = []

    for cqi in ["4G CQI rank 1", "4G CQI rank 2"]:
        median = network.loc[
            network["CQI"] == cqi, "Median"
        ].iloc[0]

        for station, sector in [
            ("Site 182", "3"),
            ("Site 2", "1"),
        ]:
            value = selected.loc[
                (selected["CQI"] == cqi)
                & (selected["Station"] == station)
                & (selected["Sector"].astype(str) == sector),
                "PartialCorrelation",
            ]

            if not value.empty:
                comparison.append({
                    "CQI": cqi,
                    "Sector": f"{station} / S{sector}",
                    "Correlation": value.iloc[0],
                    "Network median": median,
                })

    comparison_df = pd.DataFrame(comparison)

    fig, ax = plt.subplots(figsize=(10, 6))

    labels = comparison_df["CQI"].str.replace(
        "4G ", "", regex=False
    ) + "\n" + comparison_df["Sector"]

    x = range(len(comparison_df))
    ax.bar(
        x,
        comparison_df["Correlation"],
        label="Сектор",
    )
    ax.plot(
        x,
        comparison_df["Network median"],
        marker="o",
        linestyle="--",
        label="Медиана сети",
    )

    ax.set_xticks(list(x))
    ax.set_xticklabels(labels)
    ax.set_ylabel("Partial correlation")
    ax.set_title("Сравнение выбранных секторов с медианой сети")
    ax.axhline(0, linewidth=1)
    ax.legend()
    ax.grid(axis="y", alpha=0.3)

    fig.tight_layout()
    fig.savefig(report_dir / "sector_comparison.png", dpi=300)
    plt.close(fig)

    # График 3. Изменение корреляций по временным периодам.
    fig, ax = plt.subplots(figsize=(11, 6))

    for (station, cqi), group in weekly.groupby(
        ["Station", "CQI"]
    ):
        group = group.sort_values("Period")

        ax.plot(
            group["Period"],
            group["PartialCorrelation"],
            marker="o",
            label=f"{station}, {cqi.replace('4G ', '')}",
        )

    ax.axhline(0, linestyle="--", linewidth=1)
    ax.set_title("Изменение частных корреляций во времени")
    ax.set_xlabel("Временной период")
    ax.set_ylabel("Partial correlation")
    ax.tick_params(axis="x", rotation=15)
    ax.legend()
    ax.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(report_dir / "weekly_correlation.png", dpi=300)
    plt.close(fig)

    print("Графики успешно созданы:")
    print("correlation_distribution.png")
    print("sector_comparison.png")
    print("weekly_correlation.png")


if __name__ == "__main__":
    main()
