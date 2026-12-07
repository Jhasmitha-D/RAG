"""Simple model of photosynthesis rate versus light intensity."""


def photosynthesis_rate(light_lux: float, max_rate: float = 30.0, half_saturation: float = 1500.0) -> float:
    """Return O2 bubbles per minute using a saturating (Michaelis-Menten style) curve.

    The rate rises quickly at low light and levels off near max_rate,
    because another factor (usually CO2) becomes limiting.
    """
    if light_lux < 0:
        raise ValueError("light_lux must be non-negative")
    return max_rate * light_lux / (half_saturation + light_lux)


if __name__ == "__main__":
    for lux in (0, 500, 1000, 2000, 4000, 8000, 16000):
        print(f"{lux:>6} lux -> {photosynthesis_rate(lux):5.1f} bubbles/min")
