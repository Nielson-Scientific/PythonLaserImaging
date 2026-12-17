"""Run from the project root: python -m tests.move_xyz_and_read.

Centers the scan on the stage's current position and returns there on completion.
All distances are micrometres. Raw readings are written to CSV during the scan.
"""
import csv
import sys
from datetime import datetime
from decimal import Decimal
from math import isfinite
from pathlib import Path

from laser_hardware import AD3Config, DigilentAD3, ThorlabsStage
from ParameterParsing import measurement_array_to_json


# Input parameters: breadth is the full width of the scan along each axis.
X_STEP_SIZE_UM = 1
X_MEASUREMENT_BREADTH_UM = 200

Y_STEP_SIZE_UM = 1
Y_MEASUREMENT_BREADTH_UM = 200

Z_STEP_SIZE_UM = 1
Z_MEASUREMENT_BREADTH_UM = 200

ADC_CHANNEL = 1  # Zero-based: physical Scope 2, matching move_axis_and_read.py.

OUTPUT_DIRECTORY = Path(__file__).resolve().parents[1] / 'scan_results'
SAMPLE_NAME = 'xyz_scan'
INTENSITY_BIT_DEPTH = 8
# Map this voltage range to JSON intensity counts; values beyond it saturate.
# The CSV and plot use the original voltages.
JSON_MEASUREMENT_RANGE_V = (0.0, 1.0)


def axis_positions(start_um, breadth_um, step_size_um, *, center_um=None):
    """Fit full steps within the breadth, centered when start_um is None."""
    anchor_um = center_um if start_um is None else start_um
    anchor, breadth, step = (Decimal(str(value))
                             for value in (anchor_um, breadth_um, step_size_um))
    if not all(value.is_finite() for value in (anchor, breadth, step)):
        raise ValueError('Scan parameters must be finite')
    if step <= 0 or breadth < 0:
        raise ValueError('Step size must be positive and breadth must be nonnegative')
    intervals = int(breadth // step)
    start = anchor - intervals * step / 2 if start_um is None else anchor
    return [float(start + index * step) for index in range(intervals + 1)]


def scan_xyz(stage, adc, *,
             x_start_um=None, x_breadth_um=X_MEASUREMENT_BREADTH_UM,
             x_step_um=X_STEP_SIZE_UM,
             y_start_um=None, y_breadth_um=Y_MEASUREMENT_BREADTH_UM,
             y_step_um=Y_STEP_SIZE_UM,
             z_start_um=None, z_breadth_um=Z_MEASUREMENT_BREADTH_UM,
             z_step_um=Z_STEP_SIZE_UM,
             raw_csv=None):
    """Return [((x_um, y_um, z_um), voltage_v), ...], with Z varying fastest.

    Axes without an explicit start are centered on the stage's initial position.
    Each measurement follows a completed blocking move. Z returns to the first
    scan coordinate for each new X/Y pair. After the last successful reading,
    the stage returns to its initial position.
    If supplied, raw_csv is a writable text stream opened with newline=''.
    """
    initial_position = stage.position()
    xs = axis_positions(x_start_um, x_breadth_um, x_step_um, center_um=initial_position['x'])
    ys = axis_positions(y_start_um, y_breadth_um, y_step_um, center_um=initial_position['y'])
    zs = axis_positions(z_start_um, z_breadth_um, z_step_um, center_um=initial_position['z'])
    # Validate the scan and return targets before moving any axis.
    for name, positions in (('x', xs), ('y', ys), ('z', zs)):
        axis = stage.axes[name]
        axis.validate_target(initial_position[name])
        for position in positions:
            axis.validate_target(position)

    writer = None
    if raw_csv is not None:
        writer = csv.writer(raw_csv)
        writer.writerow(('x_um', 'y_um', 'z_um', 'voltage_v'))
        raw_csv.flush()

    measurements = []
    for x in xs:
        stage.stage_move_absolute(x=x)
        for y in ys:
            stage.stage_move_absolute(y=y)
            for z in zs:
                stage.stage_move_absolute(z=z)
                measurement = adc.measure()
                if writer is not None:
                    writer.writerow((x, y, z, measurement))
                    raw_csv.flush()
                measurements.append(((x, y, z), measurement))
                print(f'X={x:g}, Y={y:g}, Z={z:g} um, ADC={measurement:.6f} V')

    try:
        stage.stage_move_absolute(**initial_position)
    except Exception as exc:
        raise RuntimeError(f'Acquired all {len(measurements)} measurements, but the stage '
                           f'could not return to its initial position {initial_position} um') from exc
    return measurements


def save_measurements(measurements, output_directory=OUTPUT_DIRECTORY, *, scan_time=None):
    """Save version-2 JSON intensities on the configured voltage scale."""
    low, high = JSON_MEASUREMENT_RANGE_V
    export_points = []
    clipped = 0
    for coordinates, voltage in measurements:
        if isfinite(voltage) and not low <= voltage <= high:
            clipped += 1
            voltage = min(max(voltage, low), high)
        export_points.append((coordinates, voltage))
    exporter = measurement_array_to_json(
        export_points, sample_name=SAMPLE_NAME,
        intensity_bit_depth=INTENSITY_BIT_DEPTH,
        measurement_range=JSON_MEASUREMENT_RANGE_V,
        step_um=(X_STEP_SIZE_UM, Y_STEP_SIZE_UM, Z_STEP_SIZE_UM))
    directory = Path(output_directory).resolve()
    directory.mkdir(parents=True, exist_ok=True)
    scan_time = datetime.now() if scan_time is None else scan_time
    filename = f'xyz_scan_{scan_time:%Y%m%d_%H%M%S_%f}.json'
    path = exporter.write(directory / filename)
    print(f'Saved JSON intensities to: {path}')
    if clipped:
        print(f'JSON intensity clipped for {clipped} readings outside '
              f'{low:g} to {high:g} V.')
    return path


def plot_measurements(measurements):
    """Display all points initially; slider hides ADC values below its threshold.

    Filtering changes only the display, never the recorded or exported data.
    Return the figure and slider so callers can retain the interactive widget.
    """
    import matplotlib.pyplot as plt
    from matplotlib.cm import ScalarMappable
    from matplotlib.colors import Normalize
    from matplotlib.widgets import Slider
    import numpy as np

    if not measurements:
        raise ValueError('No measurements to plot')
    coordinates, voltages = zip(*measurements)
    coordinates = np.asarray(coordinates, dtype=float)
    voltages = np.asarray(voltages, dtype=float)
    if coordinates.shape != (len(voltages), 3) or not (
            np.isfinite(coordinates).all() and np.isfinite(voltages).all()):
        raise ValueError('Expected finite coordinate triplets and voltages')
    low, high = float(voltages.min()), float(voltages.max())
    # Give constant-valued scans a usable slider and nonzero color range.
    span = max(high - low, 0.001)
    slider_high = high + span * 0.01
    norm = Normalize(vmin=low, vmax=high if high > low else low + span)
    fig = plt.figure()
    fig.subplots_adjust(bottom=0.22, right=0.85)
    ax = fig.add_subplot(111, projection='3d')
    points = ax.scatter(*coordinates.T, c=voltages, cmap='viridis', norm=norm)
    ax.set_xlabel('X position (um)')
    ax.set_ylabel('Y position (um)')
    ax.set_zlabel('Z position (um)')
    # Hold the full scan bounds even when every point is filtered out.
    ax.set_xlim(ax.get_xlim())
    ax.set_ylim(ax.get_ylim())
    ax.set_zlim(ax.get_zlim())
    ax.set_title(f'XYZ scan: {len(voltages)}/{len(voltages)} points visible')
    fig.colorbar(ScalarMappable(norm=norm, cmap='viridis'), ax=ax,
                 label='ADC measurement (V)', pad=0.15)
    slider_ax = fig.add_axes([0.24, 0.08, 0.60, 0.03])
    slider = Slider(slider_ax, 'Minimum ADC (V)', low, slider_high,
                    valinit=low, valfmt='%.6f')

    def update(threshold):
        nonlocal points
        visible = voltages >= threshold
        points.remove()
        points = ax.scatter(*coordinates[visible].T, c=voltages[visible],
                            cmap='viridis', norm=norm)
        ax.set_title(f'XYZ scan: {int(visible.sum())}/{len(voltages)} points visible')
        fig.canvas.draw_idle()

    slider.on_changed(update)
    # Matplotlib widgets require a strong reference while their window is open.
    fig.threshold_slider = slider
    return fig, slider


def main():
    scan_time = datetime.now()
    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    csv_path = OUTPUT_DIRECTORY / f'xyz_scan_{scan_time:%Y%m%d_%H%M%S_%f}.csv'
    with csv_path.open('x', encoding='utf-8', newline='') as raw_csv:
        print(f'Writing raw readings to: {csv_path}', flush=True)
        try:
            with ThorlabsStage() as stage, DigilentAD3(AD3Config(channel=ADC_CHANNEL)) as adc:
                measurements = scan_xyz(stage, adc, raw_csv=raw_csv)
        except (Exception, KeyboardInterrupt):
            print(f'Check this CSV for readings saved before the failure: {csv_path}',
                  file=sys.stderr, flush=True)
            raise
    print(f'Collected {len(measurements)} measurements (coordinates_um, voltage_v).')
    print(f'Raw readings saved to: {csv_path}', flush=True)
    save_measurements(measurements, OUTPUT_DIRECTORY, scan_time=scan_time)

    import matplotlib.pyplot as plt

    fig, slider = plot_measurements(measurements)
    plt.show()
    return measurements


if __name__ == '__main__':
    measurements = main()
