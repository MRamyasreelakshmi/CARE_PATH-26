"""Same cases, routed with and without queue feedback. All values are assumed."""
import random

def run(feedback, seed):
    random.seed(seed)
    travel = [8, 14, 20]          # minutes to each hospital
    free_at = [[0.0, 0.0] for _ in travel]  # two doctors each
    t, total, n = 0.0, 0.0, 300
    for _ in range(n):
        t += random.expovariate(1 / 4)
        service = random.expovariate(1 / 18)
        cost = [travel[i] + (max(0, min(free_at[i]) - t - travel[i]) if feedback else 0) for i in range(3)]
        h = cost.index(min(cost))
        d = free_at[h].index(min(free_at[h]))
        start = max(t + travel[h], free_at[h][d])
        free_at[h][d] = start + service
        total += start - t
    return total / n

if __name__ == "__main__":
    for flag in (False, True):
        avg = sum(run(flag, s) for s in range(30)) / 30
        print(f"queue feedback={flag}: average time to treatment {avg:.1f} min")
