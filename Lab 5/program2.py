import csv
import numpy as np

def load_gps(path):
    times, lats, lons = [], [], []
    with open(path, newline="") as f:
        for row in csv.DictReader(f):
            times.append(float(row["time_s"])); lats.append(float(row["latitude"])); lons.append(float(row["longitude"]))
    return np.array(times), np.array(lats), np.array(lons)

def predict_fall_location(gps_path, runout_time_s):
    times, lats, lons = load_gps(gps_path)
    lat_coeffs = np.polyfit(times, lats, 2)
    lon_coeffs = np.polyfit(times, lons, 2)
    pred_lat = np.polyval(lat_coeffs, runout_time_s)
    pred_lon = np.polyval(lon_coeffs, runout_time_s)
    return float(pred_lat), float(pred_lon)

def main():
    gps_path = "gps_data.csv"; runout_time = 10800
    lat, lon = predict_fall_location(gps_path, runout_time)
    print(f"Predicted fall-down location at t={runout_time}s:")
    print(f" latitude = {lat:.6f}")
    print(f" longitude = {lon:.6f}")
if __name__ == "__main__":
    main()
    