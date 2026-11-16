# Population Density Calculator

A QGIS plugin developed by BAZL (Federal Office of Civil Aviation, Switzerland) to calculate population-density statistics for SORA assessments.

## Features

- Calculates the maximum population density within the outer boundary of the Ground Risk Buffer.
- Calculates the arithmetic mean population density within the Adjacent Ground Area.
- Supports processing selected input polygons.
- Creates an output polygon with the calculated statistics in its attribute table.

## Input data

The plugin requires:

- A polygon layer representing the complete ground area enclosed by the outer boundary of the Ground Risk Buffer.
- A SORA population-density polygon layer in **EPSG:2056 — CH1903+ / LV95**, with a numeric density field in people/km².

Population-density data are available from [data.geo.admin.ch](https://data.geo.admin.ch/browser/index.html#/collections/ch.bazl.intrinsisches-bodenrisiko_sora/items/intrinsisches-bodenrisiko_sora). Select the dataset appropriate to your assessment and use the `density_pop_km2` field.

Input area polygons are reprojected to EPSG:2056 if necessary, merged, and checked to form one continuous polygon part. Interior holes are filled automatically.

## Usage

1. Load the input area and population-density layer into QGIS.
2. Open **Calculate Population Density** from the plugin toolbar or the **SORA Tools** menu.
3. Select the input layers and population-density field.
4. Set the adjacent ground area width in kilometres.
5. Run the calculation and open the output layer's attribute table.

To process only specific input polygons, select them and enable **Selected features only**.

Areas without population-data coverage are excluded from the calculation.

For detailed instructions and calculation notes, use the **Help** button in the algorithm dialog.

## Issues and contact

Please report bugs and suggestions in the **Issues** section of this repository.

For bug reports, include your QGIS version, plugin version, and the complete error message or Processing log. Do not upload confidential data.

Contact: gis@bazl.admin.ch

## License

Copyright (C) 2026 BAZL.

Licensed under the GNU General Public License, version 3 or, at your option,
any later version (GPL-3.0-or-later).

See [LICENSE](LICENSE) for the full license text.