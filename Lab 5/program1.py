import csv, math
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.colors as mcolors
import matplotlib.cm as cm

def load_gps(path):
    times, lats, lons = [], [], []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            times.append(float(row["time_s"])); lats.append(float(row["latitude"])); lons.append(float(row["longitude"]))
    return times, lats, lons

def plot_wind_map(lats, lons, step, title, out_path):
    fig, ax = plt.subplots(figsize=(9, 8))
    segs = []
    for i in range(0, len(lats) - step, 2 * step):
        du = lons[i+step] - lons[i]; dv = lats[i+step] - lats[i]
        segs.append(((lons[i], lats[i]), (lons[i+step], lats[i+step]), math.sqrt(du**2 + dv**2)))
    speeds = [s[2] for s in segs]
    norm = mcolors.Normalize(vmin=min(speeds), vmax=max(speeds))
    cmap = plt.get_cmap("viridis")
    ax.plot(lons, lats, color="lightgray", lw=0.8, zorder=0)
    for (x0, y0), (x1, y1), sp in segs:
        ax.add_patch(mpatches.FancyArrowPatch((x0, y0), (x1, y1), arrowstyle="-|>",
                     mutation_scale=18, linewidth=2.5, color=cmap(norm(sp))))
    ax.autoscale_view()
    sm = cm.ScalarMappable(norm=norm, cmap=cmap); sm.set_array([])
    fig.colorbar(sm, ax=ax, label="Speed (degrees per segment)")
    ax.set_xlabel("Longitude"); ax.set_ylabel("Latitude"); ax.set_title(title)
    ax.set_aspect("equal", adjustable="datalim"); ax.grid(True)
    plt.savefig(out_path, dpi=200, bbox_inches="tight")

def main():
    times, lats, lons = load_gps("gps_data.csv")
    plot_wind_map(lats, lons, step=10, title="Wind Direction Map", out_path="wind_map.png")
if __name__ == "__main__":
    main()
    