"""Register <-> Voltage <-> Current conversion and hardware safety checks for H2/H723."""

from __future__ import annotations

from dataclasses import dataclass

DAC_MID = 32768
DAC_MAX = 65535
DAC_FS_V = 10.0  # AD5761R bipolar +/-10 V
RAIL_SUM_LIMIT = 49152  # |X-mid| or |Y-mid| + |Z-mid| must stay strictly inside +/-15 V rails


@dataclass(frozen=True)
class AdcRangeSpec:
    index: int
    label: str
    fs_v: float
    zero_uv: float
    rms_uv: float

    @property
    def fs_pa(self) -> float:
        return self.fs_v * 10000.0  # at 100 MOhm preamp

    @property
    def rms_pa(self) -> float:
        return self.rms_uv / 100.0

    @property
    def floor_na(self) -> float:
        return 3.0 * self.rms_pa / 1000.0


# H2_AGND_20261219_R01-R03 calibration matching stm32h7_self_controller firmware
ADC_RANGES: tuple[AdcRangeSpec, ...] = (
    AdcRangeSpec(0, "±12.288 V", 12.288, -532.416666666, 202.061688196),
    AdcRangeSpec(1, "±10.24 V", 10.24, -443.923611111, 176.207469047),
    AdcRangeSpec(2, "±6.144 V", 6.144, -406.145833333, 116.686405174),
    AdcRangeSpec(3, "±5.12 V", 5.12, -307.899305556, 96.771705646),
)


class HardwareConverter:
    """Dimsmary-inspired register/voltage/current converter for STM32H723 + 4xAD5761R + ADS8685."""

    def __init__(self, preamp_mohm: float = 100.0, use_h2_cal: bool = True, current_offset_na: float = 0.0):
        self.preamp_mohm = preamp_mohm
        self.use_h2_cal = use_h2_cal
        self.current_offset_na = current_offset_na

    @staticmethod
    def dac_volts_to_code(volts: float) -> int:
        if not -DAC_FS_V <= volts <= DAC_FS_V:
            raise ValueError(f"DAC 电压 {volts:.4f} V 超出 ±{DAC_FS_V:.0f} V 范围")
        return max(0, min(DAC_MAX, round(DAC_MID + volts * (DAC_MID / DAC_FS_V))))

    @staticmethod
    def dac_mv_to_code(mv: float) -> int:
        return HardwareConverter.dac_volts_to_code(mv / 1000.0)

    @staticmethod
    def dac_code_to_volts(code: int) -> float:
        return (code - DAC_MID) * (DAC_FS_V / DAC_MID)

    @staticmethod
    def dac_code_to_mv(code: int) -> float:
        return HardwareConverter.dac_code_to_volts(code) * 1000.0

    @staticmethod
    def sample_bias_mv_to_dac_code(sample_mv: float) -> int:
        """U10 inverts DAC_BIAS: V_sample = -V_dac_bias."""
        return HardwareConverter.dac_mv_to_code(-sample_mv)

    @staticmethod
    def dac_code_to_sample_bias_mv(code: int) -> float:
        return -HardwareConverter.dac_code_to_mv(code)

    @staticmethod
    def single_step_dac_mv(step_codes: int) -> float:
        return step_codes * (DAC_FS_V / DAC_MID) * 1000.0

    @staticmethod
    def check_rails(x_code: int, y_code: int, z_code: int) -> None:
        dx = abs(x_code - DAC_MID)
        dy = abs(y_code - DAC_MID)
        dz = abs(z_code - DAC_MID)
        if max(dx, dy) + dz >= RAIL_SUM_LIMIT:
            raise ValueError(
                f"X/Y 与 Z 叠加将触及 ±15 V 运放电源轨 (max(|dX|,|dY|)+|dZ|={max(dx, dy) + dz} >= {RAIL_SUM_LIMIT})"
            )

    @staticmethod
    def piezo_quadrant_volts(x_code: int, y_code: int, z_code: int, bias_code: int) -> dict[str, float]:
        x = HardwareConverter.dac_code_to_volts(x_code)
        y = HardwareConverter.dac_code_to_volts(y_code)
        z = HardwareConverter.dac_code_to_volts(z_code)
        b = HardwareConverter.dac_code_to_volts(bias_code)
        return {
            "U12.1 (-Y-Z)": -y - z,
            "U12.2 (Y-Z)": y - z,
            "U12.3 (X-Z)": x - z,
            "U12.4 (-X-Z)": -x - z,
            "U13.1 (-SAMPLE)": -b,
        }

    @staticmethod
    def adc_code_to_volts(code: float, range_idx: int) -> float:
        spec = ADC_RANGES[range_idx & 3]
        return (code - DAC_MID) * spec.fs_v / DAC_MID

    def adc_code_to_current_na(self, code: float, range_idx: int, *, demo: bool = False) -> float:
        spec = ADC_RANGES[range_idx & 3]
        volts = self.adc_code_to_volts(code, range_idx)
        zero_v = 0.0 if (demo or not self.use_h2_cal) else (spec.zero_uv * 1e-6)
        # Inverting TIA: I(nA) = -(V_out - V_zero) / R(MOhm) * 1000
        return -(volts - zero_v) * (1000.0 / self.preamp_mohm) + self.current_offset_na

    def target_na_to_adc_code(self, target_na: float, range_idx: int) -> int:
        """Encode nominal target current magnitude around midpoint 32768 (firmware adds zero-offset internally)."""
        spec = ADC_RANGES[range_idx & 3]
        volts = abs(target_na) * (self.preamp_mohm / 1000.0)
        delta = round(volts * DAC_MID / spec.fs_v)
        if delta <= 0 or delta >= DAC_MID - 1:
            raise ValueError(f"目标电流 {target_na} nA 超出当前量程 {spec.label}")
        return DAC_MID + delta
