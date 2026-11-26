import numpy as np, pandas as pd
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt

s = pd.read_csv("sensor_data.csv"); g = pd.read_csv("gps_data.csv")
d = s.merge(g[["time_s", "altitude_m"]], on="time_s")

print(d.describe().round(2).to_string())

d["baro_alt"] = 44330 * (1 - (d.pressure_hPa / 1013.25) ** 0.1903)

a = d[d.time_s <= 2670]
lapse = np.polyfit(a.altitude_m, a.temperature_C, 1)[0] * 1000
print(f"\nLapse rate (0-2670s): {lapse:.2f} C/km")

print("\nCorrelation matrix:\n", d[["pressure_hPa","temperature_C","humidity_percent","altitude_m","vertical_speed_mps"]].corr().round(3).to_string())
print("\nBaro vs GPS altitude: mean abs err = %.0f m, corr = %.4f" % ((d.baro_alt-d.altitude_m).abs().mean(), d.baro_alt.corr(d.altitude_m)))

dz = np.gradient(d.altitude_m, d.time_s)
print("\nHumidity first hits 0 at t =", d.time_s[d.humidity_percent==0].iloc[0], "s")
print("Largest pressure jump:", d.loc[d.pressure_hPa.diff().abs().idxmax(), ["time_s","pressure_hPa"]].tolist())
print("Max altitude (GPS):", d.altitude_m.max(), "at", d.time_s[d.altitude_m.idxmax()], "s")
print("Min pressure:", d.pressure_hPa.min(), "at", d.time_s[d.pressure_hPa.idxmin()], "s")
print("Max descent rate:", d.vertical_speed_mps.min(), "at", d.time_s[d.vertical_speed_mps.idxmin()], "s")
print("GPS-derived vs reported vertical speed corr: %.3f" % np.corrcoef(dz[1:], d.vertical_speed_mps[1:])[0,1])

fig, ax = plt.subplots(5, 1, figsize=(10, 13), sharex=True)
for a_, col, lab in zip(ax, ["pressure_hPa","temperature_C","humidity_percent","vertical_speed_mps"],
                        ["Pressure (hPa)","Temperature (°C)","Humidity (%)","Vertical speed (m/s)"]):
    a_.plot(d.time_s, d[col]); a_.set_ylabel(lab); a_.grid(True)
    a_.axvline(2700, color="r", ls="--", lw=1)
ax[4].plot(d.time_s, d.altitude_m, label="GPS"); ax[4].plot(d.time_s, d.baro_alt, "--", label="From pressure")
ax[4].set_ylabel("Altitude (m)"); ax[4].legend(); ax[4].grid(True); ax[4].axvline(2700, color="r", ls="--", lw=1)
ax[4].set_xlabel("Time (s)"); ax[0].set_title("Balloon sensor data (red dashed line = anomaly at t=2700 s)")
plt.tight_layout(); plt.savefig("sensor_analysis.png", dpi=150)
