"""Generate the published double-support trace from two pinned physical rollouts.

uv run --locked --extra duck python -m simtrail.duck fetch
uv run --locked --extra duck --with matplotlib==3.11.2 python scripts/render_footing.py
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from simtrail import duck, fault_lab as lab, slip_probe as slip


SEED = 1381
OUTPUT = Path(__file__).resolve().parents[1] / "docs/images/duck-footing.png"


def trace(model, actor, mu):
    fault = lab.FaultSpec(floor_friction=mu)
    logger = lab._Instrumentation(fault, SEED, True)
    with lab._surface(model, mu):
        duck._run_trial(
            model,
            slip._WeightTransferActor(model, actor),
            slip.FORWARD_MPS,
            fault.imu_delay_ms,
            instrumentation=logger,
        )
    rows = ((q, contact) for _, q, _, _, contact, _ in logger.rows)
    distances = list(slip._encoder_separations(model, rows))
    stats = slip._support_statistics(distances)
    widths = np.array(distances, dtype=float) * 1000
    # NaN at missing contact makes both the raw curve and its adjacent differences break.
    rates = np.abs(np.diff(widths, prepend=np.nan)) * duck.CONTROL_HZ
    return widths, rates, stats


def main():
    model, actor = duck.load(duck.cache_dir())
    fig, (top, bottom) = plt.subplots(2, 1, sharex=True, figsize=(10.8, 6.4), dpi=100)
    fig.subplots_adjust(left=0.115, right=0.96, top=0.72, bottom=0.18, hspace=0.32)
    fig.patch.set_facecolor("#fbfaf6")
    fig.text(
        0.06,
        0.91,
        "How steadily do two planted feet hold their spacing?",
        size=21,
        weight="bold",
        color="#193839",
    )
    fig.text(
        0.06,
        0.855,
        "Open Duck Mini V2   /   identical side-loading command   /   seed 1381",
        size=12.5,
        color="#455958",
    )

    for mu, color, name in [
        (0.60, "#086b64", "Reference floor"),
        (0.14, "#af4329", "Lower-friction floor"),
    ]:
        width, rate, stats = trace(model, actor, mu)
        seconds = lab.WARMUP_SECONDS + (1 + np.arange(len(width))) / duck.CONTROL_HZ
        rms = stats["fk_separation_rate_rms_m_s"] * 1000
        pairs = int(stats[slip.SUPPORT_COUNT])
        label = f"{name}  ·  μ = {mu:.2f}   |   {rms:.1f} mm/s RMS"
        # Mark individual samples so short double-support runs remain visible.
        top.plot(seconds, width, color=color, lw=1.8, marker=".", ms=2.4, label=label)
        bottom.plot(seconds, rate, color=color, lw=1.6, marker=".", ms=2.3)
        print(f"μ={mu:.2f}: {pairs} valid adjacent samples, {rms:.2f} mm/s RMS")

    for ax in (top, bottom):
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#dce2dd", lw=0.8)
        ax.axvspan(0, lab.WARMUP_SECONDS, color="#eeefe9", zorder=-3)
        ax.set_xlim(0.0, lab.PROBE_SECONDS)
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color("#abb9b3")
        ax.tick_params(colors="#364e49", labelsize=10)
    bottom.set_ylim(bottom=0)
    top.set_ylabel("Foot separation\n(mm)", fontsize=11)
    bottom.set_ylabel("Absolute rate\n(mm/s)", fontsize=11)
    bottom.set_xlabel("Simulation time (s)", fontsize=11)
    top.text(
        0.075,
        0.91,
        "Warm-up",
        transform=top.transAxes,
        ha="center",
        size=9,
        color="#65766b",
    )
    handles, labels = top.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="center left",
        bbox_to_anchor=(0.052, 0.789),
        ncol=2,
        frameon=False,
        fontsize=10.8,
        handlelength=1.9,
    )
    fig.text(
        0.06,
        0.066,
        "Foot spacing is reconstructed from joint encoders. Gaps indicate missing double support.",
        size=11.0,
        color="#365350",
    )
    fig.text(
        0.06,
        0.027,
        "A change in spacing can also reflect foot roll or backlash. This is not a direct slip or friction measurement.",
        size=10.0,
        color="#516762",
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUTPUT)
    plt.close(fig)


if __name__ == "__main__":
    main()
