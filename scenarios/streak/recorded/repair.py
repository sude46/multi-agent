def streak_points(days):
    return sum(2 if day.get("weekend") else 1 for day in days)
