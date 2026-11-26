import math
from program2 import load_gps, predict_fall_location

def e4m3(x, bias=8):
    if x == 0: return 0
    e = math.floor(math.log2(x)); m = int((x / 2**e - 1) * 8)
    return ((e + bias) << 3) | m
def b7(x): return format(e4m3(x), "08b")[1:]

def callsign_hex(cs):
    cs = cs.upper().ljust(6)
    c = [int(ch) if ch.isdigit() else 36 if ch == " " else ord(ch) - 55 for ch in cs]
    c[3:] = [v - 10 for v in c[3:]]
    n = c[0]
    for v, base in zip(c[1:], [36, 10, 27, 27, 27]): n = n * base + v
    return c, format(n, "X")

def location_hex(pred, start, power=30):
    dlat, dlon = abs(pred[0]-start[0]), abs(pred[1]-start[1])
    bits = "0" + b7(dlat) + b7(dlon) + format(power, "07b")
    return dlat, dlon, bits, format(int(bits, 2), "06X")

if __name__ == "__main__":
    t, la, lo = load_gps("gps_data.csv")
    pred = predict_fall_location("gps_data.csv", 10800)
    print("start", la[0], lo[0], "pred", pred)
    print(location_hex(pred, (la[0], lo[0])))
    print(callsign_hex("WB1UI"), callsign_hex("AB1CD"))
    