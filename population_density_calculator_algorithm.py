# -*- coding: utf-8 -*-

"""
/***************************************************************************
 PopulationDensityCalculator
                                 A QGIS plugin

 Calculates maximum population density within the Outer Limit Ground Risk
 Buffer and average population density within the adjacent area.

                              -------------------
        begin                : 2026-10-05
        copyright            : (C) 2026 by BAZL
        email                : gis@bazl.admin.ch


# SPDX-License-Identifier: GPL-3.0-or-later
***************************************************************************/
"""

__author__ = "BAZL"
__date__ = "2026-10-05"
__copyright__ = "(C) 2026 by BAZL"

__revision__ = "$Format:%H$"


import os
import processing

from qgis.PyQt.QtCore import (
    QCoreApplication,
    QVariant
)

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsFeature,
    QgsFeatureRequest,
    QgsFeatureSink,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterNumber,
    QgsProcessingParameterVectorLayer,
    QgsVectorLayer,
    QgsWkbTypes
)


class PopulationDensityCalculatorAlgorithm(
    QgsProcessingAlgorithm
):
    """
    Calculates:

    - maximum population density within the Outer Limit Ground Risk Buffer;
    - arithmetic average population density within the Adjacent Area.

    Population-density areas outside the population-density layer
    are ignored.
    """

    INPUT_AREA = "INPUT_AREA"
    POP_DENSITY_LAYER = "POP_DENSITY_LAYER"
    DENSITY_FIELD = "DENSITY_FIELD"
    ADJ_AREA_WIDTH = "ADJ_AREA_WIDTH"
    OUTPUT = "OUTPUT"

    def initAlgorithm(self, config=None):
        """
        Define the algorithm inputs and output.
        """

        # Feature source: supports "Selected features only".
        area_parameter = QgsProcessingParameterFeatureSource(
            self.INPUT_AREA,
            self.tr(
                "Input Area Layer "
                "(Outer Limit Ground Risk Buffer)"
            ),
            [QgsProcessing.TypeVectorPolygon]
        )

        area_parameter.setHelp(
            self.tr(
                "Polygon layer representing the complete ground area "
                "enclosed by the outer boundary of the Ground Risk "
                "Buffer. This includes the "
                "Operational Volume and the Ground Risk Buffer.\n\n"
                "The input may contain a single polygon or multiple "
                "polygons that form one polygon part after merging. "
                "Enable 'Selected features only' to process only "
                "the selected polygons.\n\n"
                "A valid source CRS must be defined. The input is "
                "reprojected to EPSG:2056 when necessary."
            )
        )

        self.addParameter(
            area_parameter
        )

        # Vector layer: no "Selected features only" option.
        population_parameter = QgsProcessingParameterVectorLayer(
            self.POP_DENSITY_LAYER,
            self.tr(
                "Population Density Layer (SORA)"
            ),
            [QgsProcessing.TypeVectorPolygon]
        )

        population_parameter.setHelp(
            self.tr(
                "Polygon layer containing population density "
                "in people per square kilometre. "
                "The layer must use EPSG:2056 "
                "(CH1903+ / LV95).\n\n"
                "The complete layer is used, regardless of "
                "any selected features."
            )
        )

        self.addParameter(
            population_parameter
        )

        density_parameter = QgsProcessingParameterField(
            self.DENSITY_FIELD,
            self.tr(
                "Population density field "
                "(people/km2)"
            ),
            parentLayerParameterName=self.POP_DENSITY_LAYER,
            type=QgsProcessingParameterField.Numeric
        )

        density_parameter.setHelp(
            self.tr(
                "Select a numeric field containing "
                "population density in people per "
                "square kilometre."
            )
        )

        self.addParameter(
            density_parameter
        )

        adj_area_parameter = QgsProcessingParameterNumber(
            self.ADJ_AREA_WIDTH,
            self.tr(
                "Adjacent ground area width (km)"
            ),
            type=QgsProcessingParameterNumber.Double,
            defaultValue=5.0,
            minValue=0.0
        )

        adj_area_parameter.setMetadata({
            "widget_wrapper": {
                "decimals": 1
            }
        })

        self.addParameter(
            adj_area_parameter
        )

        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr(
                    "Output Polygon with "
                    "Density Statistics (in Attribute Table)"
                ),
                QgsProcessing.TypeVector
            )
        )

    def processAlgorithm(
        self,
        parameters,
        context,
        feedback
    ):
        """
        Execute the population-density calculation.
        """

        # ---------------------------------------------------------
        # Read Processing sources
        # ---------------------------------------------------------

        area_source = self.parameterAsSource(
            parameters,
            self.INPUT_AREA,
            context
        )

        population_source = self.parameterAsSource(
            parameters,
            self.POP_DENSITY_LAYER,
            context
        )

        density_field = self.parameterAsString(
            parameters,
            self.DENSITY_FIELD,
            context
        )

        adj_area_width_km = self.parameterAsDouble(
            parameters,
            self.ADJ_AREA_WIDTH,
            context
        )

        # ---------------------------------------------------------
        # Validate Processing sources
        # ---------------------------------------------------------

        if area_source is None:
            raise QgsProcessingException(
                self.tr(
                    "The Outer Limit Ground Risk Buffer layer "
                    "could not be loaded."
                )
            )

        if population_source is None:
            raise QgsProcessingException(
                self.tr(
                    "The population density layer "
                    "could not be loaded."
                )
            )

        # ---------------------------------------------------------
        # Create a working layer respecting the input selection
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Preparing the input area, respecting "
                "'Selected features only' when enabled..."
            )
        )

        area_layer = area_source.materialize(
            QgsFeatureRequest(),
            feedback
        )

        if area_layer is None or not area_layer.isValid():
            raise QgsProcessingException(
                self.tr(
                    "The input area could not be prepared."
                )
            )

        if area_layer.featureCount() == 0:
            raise QgsProcessingException(
                self.tr(
                    "The input area contains no features. "
                    "If 'Selected features only' is enabled, "
                    "select at least one polygon in the input layer."
                )
            )

        feedback.pushInfo(
            self.tr(
                "Number of input features to process: {}"
            ).format(
                area_layer.featureCount()
            )
        )

        # ---------------------------------------------------------
        # Validate adjacent ground area width
        # ---------------------------------------------------------

        adj_area_width_km = round(
            adj_area_width_km,
            1
        )

        if adj_area_width_km <= 0:
            raise QgsProcessingException(
                self.tr(
                    "The adjacent ground area width "
                    "cannot be negative or 0."
                )
            )

        adj_area_width_m = (
            adj_area_width_km * 1000.0
        )

        # ---------------------------------------------------------
        # Validate geometry types
        # ---------------------------------------------------------

        if (
            area_layer.geometryType()
            != QgsWkbTypes.PolygonGeometry
        ):
            raise QgsProcessingException(
                self.tr(
                    "The Outer Limit Ground Risk Buffer layer "
                    "must be a polygon layer."
                )
            )

        if (
            QgsWkbTypes.geometryType(
                population_source.wkbType()
            )
            != QgsWkbTypes.PolygonGeometry
        ):
            raise QgsProcessingException(
                self.tr(
                    "The population density layer "
                    "must be a polygon layer."
                )
            )

        # ---------------------------------------------------------
        # Define target CRS
        # ---------------------------------------------------------

        target_crs = QgsCoordinateReferenceSystem(
            "EPSG:2056"
        )

        if not target_crs.isValid():
            raise QgsProcessingException(
                self.tr(
                    "The target CRS EPSG:2056 "
                    "could not be loaded."
                )
            )

        feedback.pushInfo(
            self.tr(
                "Target CRS for the calculation: "
                "EPSG:2056 - CH1903+ / LV95"
            )
        )

        # ---------------------------------------------------------
        # Population-density layer must be EPSG:2056
        # ---------------------------------------------------------

        if (
            population_source.sourceCrs()
            != target_crs
        ):
            raise QgsProcessingException(
                self.tr(
                    "The population density layer must use "
                    "EPSG:2056 (CH1903+ / LV95)."
                )
            )

        feedback.pushInfo(
            self.tr(
                "The population density layer uses "
                "EPSG:2056."
            )
        )

        # ---------------------------------------------------------
        # Reproject Outer Limit Ground Risk Buffer to EPSG:2056
        # ---------------------------------------------------------

        if (
            area_source.sourceCrs()
            == target_crs
        ):
            feedback.pushInfo(
                self.tr(
                    "The Outer Limit Ground Risk Buffer already uses "
                    "EPSG:2056."
                )
            )

            ovgrb_volume = area_layer

        else:
            feedback.pushInfo(
                self.tr(
                    "Reprojecting the Outer Limit Ground Risk Buffer "
                    "to EPSG:2056..."
                )
            )

            ovgrb_volume = processing.run(
                "native:reprojectlayer",
                {
                    "INPUT": area_layer,
                    "TARGET_CRS": target_crs,
                    "OUTPUT": "memory:"
                },
                context=context,
                feedback=feedback
            )["OUTPUT"]

        # ---------------------------------------------------------
        # Convert input geometries to 2D if necessary
        # ---------------------------------------------------------

        if (
            QgsWkbTypes.hasZ(ovgrb_volume.wkbType())
            or QgsWkbTypes.hasM(ovgrb_volume.wkbType())
        ):
            feedback.pushInfo(
                self.tr(
                    "Converting input geometries to 2D "
                    "by removing Z and M values..."
                )
            )

            ovgrb_volume = processing.run(
                "native:dropmzvalues",
                {
                    "INPUT": ovgrb_volume,
                    "DROP_Z_VALUES": True,
                    "DROP_M_VALUES": True,
                    "OUTPUT": "memory:"
                },
                context=context,
                feedback=feedback
            )["OUTPUT"]

        # ---------------------------------------------------------
        # Dissolve input polygons and check polygon parts
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Merging input polygons..."
            )
        )

        dissolved_area = processing.run(
            "native:dissolve",
            {
                "INPUT": ovgrb_volume,
                "FIELD": [],
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        # ---------------------------------------------------------
        # Remove all interior holes from the dissolved area
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Removing interior holes from the merged input area..."
            )
        )

        dissolved_area = processing.run(
            "native:deleteholes",
            {
                "INPUT": dissolved_area,
                "MIN_AREA": 0.0,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        # Dissolve can produce one multipart feature.
        # Split it into individual polygon parts for validation.
        singlepart_area = processing.run(
            "native:multiparttosingleparts",
            {
                "INPUT": dissolved_area,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        polygon_count = 0

        for feature in singlepart_area.getFeatures():
            if not feature.hasGeometry():
                continue

            geometry = feature.geometry()

            if geometry.isNull() or geometry.isEmpty():
                continue

            if geometry.area() <= 0:
                continue

            polygon_count += 1

        if polygon_count == 0:
            raise QgsProcessingException(
                self.tr(
                    "The input does not contain a "
                    "non-empty polygon area."
                )
            )

        if polygon_count > 1:
            raise QgsProcessingException(
                self.tr(
                    "The input contains {} separate polygon "
                    "parts after merging. Provide a single "
                    "polygon area or polygons that merge "
                    "into one polygon part."
                ).format(polygon_count)
            )

        # Use the dissolved area for all subsequent calculations.
        ovgrb_volume = dissolved_area

        feedback.pushInfo(
            self.tr(
                "Input validation successful: "
                "one polygon part remains after merging."
            )
        )

        # ---------------------------------------------------------
        # Create Adjacent Area buffer
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Creating the buffer around "
                "the Outer Limit Ground Risk Buffer..."
            )
        )

        buffered_area = processing.run(
            "native:buffer",
            {
                "INPUT": ovgrb_volume,
                "DISTANCE": adj_area_width_m,
                "SEGMENTS": 8,
                "END_CAP_STYLE": 0,
                "JOIN_STYLE": 0,
                "MITER_LIMIT": 2,
                "DISSOLVE": True,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        # ---------------------------------------------------------
        # Select candidates for Outer Limit Ground Risk Buffer
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Selecting population features "
                "for the Outer Limit Ground Risk Buffer..."
            )
        )

        ovgrb_request = QgsFeatureRequest()

        ovgrb_request.setFilterRect(
            ovgrb_volume.extent()
        )

        ovgrb_request.setFlags(
            QgsFeatureRequest.ExactIntersect
        )

        ovgrb_candidates = QgsVectorLayer(
            "Polygon?crs={}&index=yes".format(
                population_source.sourceCrs().authid()
            ),
            "ovgrb_candidates",
            "memory"
        )

        ovgrb_candidates.dataProvider().addAttributes(
            population_source.fields()
        )

        ovgrb_candidates.updateFields()

        ovgrb_candidate_features = list(
            population_source.getFeatures(
                ovgrb_request
            )
        )

        ovgrb_candidates.dataProvider().addFeatures(
            ovgrb_candidate_features
        )

        ovgrb_candidates.updateExtents()

        feedback.pushInfo(
            self.tr(
                "ovgrb candidates: {}"
            ).format(
                len(ovgrb_candidate_features)
            )
        )

        # ---------------------------------------------------------
        # Maximum density in Outer Limit Ground Risk Buffer
        # ---------------------------------------------------------

        ovgrb_intersection = processing.run(
            "native:intersection",
            {
                "INPUT": ovgrb_candidates,
                "OVERLAY": ovgrb_volume,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        maximum_density = None

        for feature in ovgrb_intersection.getFeatures():
            value = feature[density_field]

            if value is None:
                continue

            try:
                value = float(value)
            except (TypeError, ValueError):
                continue

            if value < 0:
                continue

            if (
                maximum_density is None
                or value > maximum_density
            ):
                maximum_density = value

        # ---------------------------------------------------------
        # Create Adjacent Area ring
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Creating the adjacent area ring..."
            )
        )

        adj_area_ring = processing.run(
            "native:difference",
            {
                "INPUT": buffered_area,
                "OVERLAY": ovgrb_volume,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        # ---------------------------------------------------------
        # Select candidates for adjacent area ring
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Selecting population features "
                "for the adjacent area ring..."
            )
        )

        ring_request = QgsFeatureRequest()

        ring_request.setFilterRect(
            adj_area_ring.extent()
        )

        ring_request.setFlags(
            QgsFeatureRequest.ExactIntersect
        )

        ring_candidates = QgsVectorLayer(
            "Polygon?crs={}&index=yes".format(
                population_source.sourceCrs().authid()
            ),
            "ring_candidates",
            "memory"
        )

        ring_candidates.dataProvider().addAttributes(
            population_source.fields()
        )

        ring_candidates.updateFields()

        ring_candidate_features = list(
            population_source.getFeatures(
                ring_request
            )
        )

        ring_candidates.dataProvider().addFeatures(
            ring_candidate_features
        )

        ring_candidates.updateExtents()

        feedback.pushInfo(
            self.tr(
                "Ring candidates: {}"
            ).format(
                len(ring_candidate_features)
            )
        )

        # ---------------------------------------------------------
        # Intersect adjacent area ring with density layer
        # ---------------------------------------------------------

        ring_intersection = processing.run(
            "native:intersection",
            {
                "INPUT": ring_candidates,
                "OVERLAY": adj_area_ring,
                "OUTPUT": "memory:"
            },
            context=context,
            feedback=feedback
        )["OUTPUT"]

        # ---------------------------------------------------------
        # Arithmetic average density in Adjacent Area
        # ---------------------------------------------------------

        ring_sum = 0.0
        ring_count = 0

        for feature in ring_intersection.getFeatures():
            value = feature[density_field]

            if value is None:
                continue

            try:
                value = float(value)
            except (TypeError, ValueError):
                continue

            if value < 0:
                continue

            ring_sum += value
            ring_count += 1

        if ring_count > 0:
            avg_adj_area_density = (
                ring_sum / ring_count
            )

        else:
            # No valid population-density values
            # exist inside the ring.
            avg_adj_area_density = None

        # ---------------------------------------------------------
        # Create output geometry
        # ---------------------------------------------------------

        output_geometry = None

        for feature in adj_area_ring.getFeatures():
            if not feature.hasGeometry():
                continue

            geometry = feature.geometry()

            if geometry is None or geometry.isEmpty():
                continue

            if output_geometry is None:
                output_geometry = QgsGeometry(
                    geometry
                )

            else:
                output_geometry = output_geometry.combine(
                    geometry
                )

        if output_geometry is None:
            raise QgsProcessingException(
                self.tr(
                    "The adjacent area output geometry "
                    "is empty."
                )
            )

        output_geometry = (
            output_geometry.makeValid()
        )

        if output_geometry is None:
            raise QgsProcessingException(
                self.tr(
                    "The adjacent area output geometry "
                    "could not be made valid."
                )
            )

        if output_geometry.isEmpty():
            raise QgsProcessingException(
                self.tr(
                    "The adjacent area output geometry "
                    "is empty."
                )
            )

        # ---------------------------------------------------------
        # Create output fields
        # ---------------------------------------------------------

        output_fields = QgsFields()

        area_type_field = QgsField(
            "area_type",
            QVariant.String
        )

        output_fields.append(
            area_type_field
        )

        adj_area_field = QgsField(
            "adj_gnd_area_width_km",
            QVariant.Double
        )

        adj_area_field.setPrecision(
            3
        )

        output_fields.append(
            adj_area_field
        )

        max_density_field = QgsField(
            "max_density_ppl_km2_in_ovgrb",
            QVariant.Double
        )

        max_density_field.setPrecision(
            2
        )

        output_fields.append(
            max_density_field
        )

        average_density_field = QgsField(
            "avg_density_ppl_km2_adj",
            QVariant.Double
        )

        average_density_field.setPrecision(
            2
        )

        output_fields.append(
            average_density_field
        )

        area_field = QgsField(
            "adj_area_km2",
            QVariant.Double
        )

        area_field.setPrecision(
            2
        )

        output_fields.append(
            area_field
        )

        # ---------------------------------------------------------
        # Create output sink
        # ---------------------------------------------------------

        sink, destination_id = self.parameterAsSink(
            parameters,
            self.OUTPUT,
            context,
            output_fields,
            QgsWkbTypes.MultiPolygon,
            population_source.sourceCrs()
        )

        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(
                    parameters,
                    self.OUTPUT
                )
            )

        output_area_km2 = (
            output_geometry.area()
            / 1_000_000.0
        )

        output_feature = QgsFeature(
            output_fields
        )

        output_feature.setGeometry(
            output_geometry
        )

        output_feature.setAttributes([
            "Adjacent Area",
            adj_area_width_km,
            maximum_density,
            avg_adj_area_density,
            output_area_km2
        ])

        sink.addFeature(
            output_feature,
            QgsFeatureSink.Flag.FastInsert
        )

        feedback.pushInfo(
            self.tr(
                "Population density calculation "
                "completed."
            )
        )

        return {
            self.OUTPUT: destination_id
        }

    def name(self):
        """
        Technical algorithm identifier.
        """

        return "calculate_population_density"

    def displayName(self):
        """
        User-visible algorithm name.
        """

        return self.tr(
            "Calculate Population Density"
        )

    def group(self):
        """
        User-visible Processing group name.
        """

        return self.tr(
            "SORA Tools"
        )

    def groupId(self):
        """
        Technical Processing group identifier.
        """

        return "sora_tools"

    def tr(self, string):
        return QCoreApplication.translate(
            "Processing",
            string
        )

    def shortHelpString(self):
        return self.tr(
            """
            Calculates the maximum population density within the outer boundary of the Ground Risk Buffer and the average population density within the Adjacent Ground Area.

            <b>Input Area Layer:</b> Select the complete ground area enclosed by the outer boundary of the Ground Risk Buffer. A single polygon or multiple polygons that dissolve into one polygon are accepted. Enable <i>Selected features only</i> to process only the selected polygons. Interior holes are filled automatically, and height values are removed.

            <b>Population Density Layer (SORA):</b> Download intrinsisches-bodenrisiko_sora_200_2056.gpkg (or intrinsisches-bodenrisiko_sora_100_2056.gpkg according to your procedures) from <a href="https://data.geo.admin.ch/browser/index.html#/collections/ch.bazl.intrinsisches-bodenrisiko_sora/items/intrinsisches-bodenrisiko_sora?.asset=asset-intrinsisches-bodenrisiko_sora_200_2056-gpkg">data.geo.admin.ch</a>, drag and drop it into QGIS, and select it.

            <b>Population density field:</b> Select <code>density_pop_km2</code>.

            <b>Adjacent ground area width (km):</b> Default: 5.0 km. Adjust to your assessment.

            <b>Output Polygon with Density Statistics:</b> Keep as a temporary layer or choose e.g. save to GeoPackage.

            <b>Check Help Button below for more Information.</b>
            """
        )

    def helpUrl(self):
        return (
            "file:///"
            + os.path.join(
                os.path.dirname(__file__),
                "help",
                "calculate_population_density.html"
            ).replace("\\", "/")
        )

    def createInstance(self):
        return PopulationDensityCalculatorAlgorithm()