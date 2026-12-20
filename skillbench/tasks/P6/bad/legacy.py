"""Unit conversions for the spectroscopy pipeline."""

C_LIGHT = 2.99792458e8  # m / s


def wavelength_to_frequency(wavelength_nm: float) -> float:
    """Convert a vacuum wavelength to a frequency.

    Args:
        wavelength_nm: Vacuum wavelength in nanometers.

    Returns:
        Frequency in hertz.
    """
    return C_LIGHT / (wavelength_nm * 1e-9)


def frequency_to_wavelength(frequency_hz: float) -> float:
    """Convert a frequency to a vacuum wavelength.

    Args:
        frequency_hz: Frequency in hertz.

    Returns:
        Vacuum wavelength in nanometers.
    """
    return C_LIGHT / frequency_hz * 1e9


def wavelength_to_wavenumber(wavelength_nm: float) -> float:
    """Convert a vacuum wavelength to a wavenumber.

    Parameters
    ----------
    wavelength_nm : float
        Vacuum wavelength [nm].

    Returns
    -------
    float
        Wavenumber [1/cm].
    """
    return 1e7 / wavelength_nm
