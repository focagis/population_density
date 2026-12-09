# -*- coding: utf-8 -*-

"""
/***************************************************************************
 PopulationDensityCalculator
                                 A QGIS plugin

 Calculates maximum population density within the Outer Limit Ground Risk
 Buffer and arithmetic average population density within the Adjacent Area.

                             -------------------
        begin                : 2026-10-05
        copyright            : (C) 2026 by BAZL
        email                : gis@bazl.admin.ch

 SPDX-License-Identifier: GPL-3.0-or-later
***************************************************************************/
"""

__author__ = "BAZL"
__date__ = "2026-10-05"
__copyright__ = "(C) 2026 by BAZL"
__revision__ = "$Format:%H$"


import math
import os

import processing

from qgis.PyQt.QtCore import (
    QCoreApplication,
    QTimer,
    QUrl,
    QVariant,
)

from qgis.PyQt.QtWidgets import QDoubleSpinBox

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
    QgsProcessingParameterEnum,
    QgsProcessingParameterFeatureSink,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterNumber,
    QgsProcessingParameterVectorLayer,
    QgsProcessingUtils,
    QgsVectorLayer,
    QgsWkbTypes,
)

from qgis.gui import (
    QgsAbstractProcessingParameterWidgetWrapper,
    QgsProcessingGui,
)


class ConditionalBufferWidthWidgetWrapper(
    QgsAbstractProcessingParameterWidgetWrapper
):
    """
    Numeric widget for CV and GRB widths.

    In the standard Processing dialog, the widget and its label
    are shown only in Flight Geometry mode.

    Values are preserved when the widget is hidden.
    """

    INPUT_TYPE_PARAMETER = "INPUT_TYPE"
    FLIGHT_GEOMETRY_INDEX = 0

    def __init__(
        self,
        param,
        dialog,
        row=0,
        col=0,
        **kwargs
    ):
        # The metadata factory passes a dialog, whereas the base
        # constructor expects a Processing widget type.
        dialog_name = dialog.__class__.__name__

        if dialog_name == "BatchAlgorithmDialog":
            widget_type = QgsProcessingGui.Batch
        elif dialog_name == "ModelerParametersDialog":
            widget_type = QgsProcessingGui.Modeler
        else:
            widget_type = QgsProcessingGui.Standard

        super().__init__(
            param,
            widget_type
        )

        self.setDialog(dialog)

        self._input_type_wrapper = None
        self._spin_box = None

    def createWidget(self):
        self._spin_box = QDoubleSpinBox()
        self._spin_box.setDecimals(1)
        self._spin_box.setRange(
            0.0,
            1_000_000_000.0
        )
        self._spin_box.setSingleStep(1.0)
        self._spin_box.setSuffix(" m")
        self._spin_box.setValue(0.0)

        self._spin_box.valueChanged.connect(
            self._emit_value_changed
        )

        return self._spin_box

    def _emit_value_changed(self, *args):
        self.widgetValueHasChanged.emit(self)

    def setWidgetValue(self, value, context):
        try:
            numeric_value = float(value)
        except (TypeError, ValueError, OverflowError):
            numeric_value = 0.0

        if not math.isfinite(numeric_value):
            numeric_value = 0.0

        self._spin_box.setValue(numeric_value)

    def widgetValue(self):
        return self._spin_box.value()

    def postInitialize(self, wrappers):
        super().postInitialize(wrappers)

        # Conditional visibility is intended for the standard dialog.
        if self.type() != QgsProcessingGui.Standard:
            return

        for wrapper in wrappers:
            definition = wrapper.parameterDefinition()

            if (
                definition is not None
                and definition.name() == self.INPUT_TYPE_PARAMETER
            ):
                self._input_type_wrapper = wrapper

                wrapper.widgetValueHasChanged.connect(
                    self._update_visibility
                )

                break

        self._update_visibility()

        # Apply again once the dialog layout is initialized.
        QTimer.singleShot(
            0,
            self._update_visibility
        )

    def _update_visibility(self, *args):
        if self._input_type_wrapper is None:
            return

        value = self._input_type_wrapper.parameterValue()

        try:
            visible = (
                int(value) == self.FLIGHT_GEOMETRY_INDEX
            )
        except (TypeError, ValueError):
            visible = True

        widget = self.wrappedWidget()

        if widget is not None:
            widget.setVisible(visible)

        label = self.wrappedLabel()

        if label is not None:
            label.setVisible(visible)


class PopulationDensityCalculatorAlgorithm(
    QgsProcessingAlgorithm
):
    """
    Calculates:

    - maximum population density within the Outer Limit Ground
      Risk Buffer;
    - arithmetic average population density within the
      Adjacent Area.

    Areas outside the population-density layer are ignored.

    CV and GRB widths are entered in metres.
    Adjacent Area width is entered in kilometres.
    """

    INPUT_AREA = "INPUT_AREA"
    INPUT_TYPE = "INPUT_TYPE"
    CV_WIDTH = "CV_WIDTH"
    GRB_WIDTH = "GRB_WIDTH"
    POP_DENSITY_LAYER = "POP_DENSITY_LAYER"
    DENSITY_FIELD = "DENSITY_FIELD"
    ADJ_AREA_WIDTH = "ADJ_AREA_WIDTH"
    OUTPUT = "OUTPUT"

    FLIGHT_GEOMETRY = 0
    OUTER_LIMIT_GRB = 1

    def initAlgorithm(self, config=None):
        """
        Define algorithm inputs and output.
        """

        # ---------------------------------------------------------
        # Input geometry
        # ---------------------------------------------------------

        area_parameter = QgsProcessingParameterFeatureSource(
            self.INPUT_AREA,
            self.tr("Input Geometry Layer"),
            [QgsProcessing.TypeVectorPolygon]
        )

        area_parameter.setHelp(
            self.tr(
                "Polygon layer representing either the Flight Geometry "
                " or an already prepared Outer Limit "
                "Ground Risk Buffer.\n\n"
                "Choose the corresponding Input Geometry Type below.\n\n"
                "A single polygon or multiple polygons that dissolve "
                "into one polygon part are accepted. Enable "
                "'Selected features only' to process only the selected "
                "polygons.\n\n"
                "Interior holes are filled automatically. Z and M "
                "values are removed.\n\n"
                "A valid source CRS must be defined. The input is "
                "reprojected to EPSG:2056 when necessary."
            )
        )

        self.addParameter(area_parameter)

        # ---------------------------------------------------------
        # Input geometry type
        # ---------------------------------------------------------

        input_type_parameter = QgsProcessingParameterEnum(
            self.INPUT_TYPE,
            self.tr("Input Geometry Type"),
            options=[
                self.tr(
                    "Flight Geometry"
                ),
                self.tr(
                    "Outer Limit Ground Risk Buffer"
                ),
            ],
            defaultValue=self.OUTER_LIMIT_GRB
        )

        input_type_parameter.setHelp(
            self.tr(
                "Flight Geometry: the input is "
                "first buffered by the Contingency Volume width and "
                "then by the Ground Risk Buffer width.\n\n"
                "Outer Limit Ground Risk Buffer: the input already "
                "represents the complete ground area enclosed by "
                "the outer boundary of the Ground Risk Buffer. "
                "No additional CV or GRB buffer is applied."
            )
        )

        self.addParameter(input_type_parameter)

        # ---------------------------------------------------------
        # Contingency Volume width, metres
        # ---------------------------------------------------------

        cv_parameter = QgsProcessingParameterNumber(
            self.CV_WIDTH,
            self.tr("Contingency Volume width (m)"),
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.0,
            minValue=0.0,
            maxValue=1_000_000_000.0
        )

        cv_parameter.setMetadata({
            "widget_wrapper": {
                "class": ConditionalBufferWidthWidgetWrapper,
                "decimals": 1,
            }
        })

        cv_parameter.setHelp(
            self.tr(
                "Additional outward buffer distance in metres used "
                "to create the Contingency Volume from the input.\n\n"
                "A value of 0 applies no CV buffer. Use 0 if your "
                "input already represents the Contingency Volume.\n\n"
                "Only used in Flight Geometry"
                "mode. In Outer Limit Ground Risk Buffer mode, "
                "this value is ignored."
            )
        )

        self.addParameter(cv_parameter)

        # ---------------------------------------------------------
        # Ground Risk Buffer width, metres
        # ---------------------------------------------------------

        grb_parameter = QgsProcessingParameterNumber(
            self.GRB_WIDTH,
            self.tr("Ground Risk Buffer width (m)"),
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.0,
            minValue=0.0,
            maxValue=1_000_000_000.0
        )

        grb_parameter.setMetadata({
            "widget_wrapper": {
                "class": ConditionalBufferWidthWidgetWrapper,
                "decimals": 1,
            }
        })

        grb_parameter.setHelp(
            self.tr(
                "Additional outward buffer distance in metres "
                "applied to the Contingency Volume to create "
                "the Outer Limit Ground Risk Buffer.\n\n"
                "Must be greater than 0 in Flight Geometry "
                "mode.\n\n"
                "In Outer Limit Ground Risk Buffer mode, "
                "this value is ignored."
            )
        )

        self.addParameter(grb_parameter)

        # ---------------------------------------------------------
        # Population density layer
        # ---------------------------------------------------------

        population_parameter = QgsProcessingParameterVectorLayer(
            self.POP_DENSITY_LAYER,
            self.tr("Population Density Layer (SORA)"),
            [QgsProcessing.TypeVectorPolygon]
        )

        population_parameter.setHelp(
            self.tr(
                "Polygon layer containing population density "
                "in people per square kilometre.\n\n"
                "The layer must use EPSG:2056 "
                "(CH1903+ / LV95).\n\n"
                "The complete layer is used, regardless of "
                "any selected features."
            )
        )

        self.addParameter(population_parameter)

        # ---------------------------------------------------------
        # Population density field
        # ---------------------------------------------------------

        density_parameter = QgsProcessingParameterField(
            self.DENSITY_FIELD,
            self.tr(
                "Population density field (people/km2)"
            ),
            parentLayerParameterName=self.POP_DENSITY_LAYER,
            type=QgsProcessingParameterField.Numeric
        )

        density_parameter.setHelp(
            self.tr(
                "Select a numeric field containing population "
                "density in people per square kilometre."
            )
        )

        self.addParameter(density_parameter)

        # ---------------------------------------------------------
        # Adjacent Area width, kilometres
        # ---------------------------------------------------------

        adjacent_parameter = QgsProcessingParameterNumber(
            self.ADJ_AREA_WIDTH,
            self.tr("Adjacent ground area width (km)"),
            type=QgsProcessingParameterNumber.Double,
            defaultValue=5.0,
            minValue=0.0
        )

        adjacent_parameter.setMetadata({
            "widget_wrapper": {
                "decimals": 1
            }
        })

        adjacent_parameter.setHelp(
            self.tr(
                "Width in kilometres of the Adjacent Ground Area "
                "outside the Outer Limit Ground Risk Buffer.\n\n"
                "Must be greater than 0. Default: 5.0 km."
            )
        )

        self.addParameter(adjacent_parameter)

        # ---------------------------------------------------------
        # Output
        # ---------------------------------------------------------

        self.addParameter(
            QgsProcessingParameterFeatureSink(
                self.OUTPUT,
                self.tr(
                    "Output Polygon with Density Statistics "
                    "(in Attribute Table)"
                ),
                QgsProcessing.TypeVectorPolygon
            )
        )

    def _run(
        self,
        algorithm_id,
        parameters,
        context,
        feedback
    ):
        """
        Run a child algorithm and return a QgsVectorLayer.

        String output references are resolved through the same
        Processing context.
        """

        if feedback.isCanceled():
            raise QgsProcessingException(
                self.tr(
                    "Processing was canceled."
                )
            )

        result = processing.run(
            algorithm_id,
            parameters,
            context=context,
            feedback=feedback,
            is_child_algorithm=True
        )

        output = result.get("OUTPUT")

        if isinstance(output, QgsVectorLayer):
            output_layer = output

        elif isinstance(output, str):
            output_layer = QgsProcessingUtils.mapLayerFromString(
                output,
                context
            )

        else:
            output_layer = None

        if (
            not isinstance(output_layer, QgsVectorLayer)
            or not output_layer.isValid()
        ):
            raise QgsProcessingException(
                self.tr(
                    "The output of Processing algorithm '{}' "
                    "could not be resolved to a valid vector layer."
                ).format(algorithm_id)
            )

        return output_layer

    def _buffer(
        self,
        layer,
        distance_m,
        context,
        feedback
    ):
        """
        Create a dissolved polygon buffer.
        """

        return self._run(
            "native:buffer",
            {
                "INPUT": layer,
                "DISTANCE": distance_m,
                "SEGMENTS": 8,
                "END_CAP_STYLE": 0,
                "JOIN_STYLE": 0,
                "MITER_LIMIT": 2,
                "DISSOLVE": True,
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

    def _valid_density(self, value):
        """
        Return a finite non-negative density or None.
        """

        try:
            density = float(value)
        except (TypeError, ValueError, OverflowError):
            return None

        if not math.isfinite(density) or density < 0:
            return None

        return density
    

    def round_output_value(self, value):
        """Round an output value to one decimal place, preserving NULL."""

        if value is None:
            return None

        return round(float(value), 1)
    

    def _has_positive_area(self, feature):
        """
        Check whether a feature contains non-empty polygon area.
        """

        if not feature.hasGeometry():
            return False

        geometry = feature.geometry()

        return (
            not geometry.isNull()
            and not geometry.isEmpty()
            and geometry.area() > 0
        )

    def _extract_candidates(
        self,
        source,
        extent,
        feedback
    ):
        """
        Materialize population polygons intersecting an extent.
        """

        request = QgsFeatureRequest()
        request.setFilterRect(extent)
        request.setFlags(
            QgsFeatureRequest.ExactIntersect
        )

        candidates = source.materialize(
            request,
            feedback
        )

        if candidates is None or not candidates.isValid():
            raise QgsProcessingException(
                self.tr(
                    "Population-density candidate features "
                    "could not be prepared."
                )
            )

        return candidates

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
        # Read inputs
        # ---------------------------------------------------------

        area_source = self.parameterAsSource(
            parameters,
            self.INPUT_AREA,
            context
        )

        input_type = self.parameterAsEnum(
            parameters,
            self.INPUT_TYPE,
            context
        )

        cv_width_m = self.parameterAsDouble(
            parameters,
            self.CV_WIDTH,
            context
        )

        grb_width_m = self.parameterAsDouble(
            parameters,
            self.GRB_WIDTH,
            context
        )

        population_layer = self.parameterAsVectorLayer(
            parameters,
            self.POP_DENSITY_LAYER,
            context
        )

        density_field = self.parameterAsString(
            parameters,
            self.DENSITY_FIELD,
            context
        )

        adjacent_width_km = self.parameterAsDouble(
            parameters,
            self.ADJ_AREA_WIDTH,
            context
        )

        # ---------------------------------------------------------
        # Validate sources
        # ---------------------------------------------------------

        if area_source is None:
            raise QgsProcessingException(
                self.tr(
                    "The input geometry layer could not be loaded."
                )
            )

        if (
            population_layer is None
            or not population_layer.isValid()
        ):
            raise QgsProcessingException(
                self.tr(
                    "The population density layer could not be loaded."
                )
            )

        if (
            QgsWkbTypes.geometryType(area_source.wkbType())
            != QgsWkbTypes.PolygonGeometry
        ):
            raise QgsProcessingException(
                self.tr(
                    "The input geometry layer must be a polygon layer."
                )
            )

        if (
            population_layer.geometryType()
            != QgsWkbTypes.PolygonGeometry
        ):
            raise QgsProcessingException(
                self.tr(
                    "The population density layer must be "
                    "a polygon layer."
                )
            )

        if (
            population_layer.fields().indexFromName(density_field)
            < 0
        ):
            raise QgsProcessingException(
                self.tr(
                    "The selected population density field "
                    "does not exist."
                )
            )

        if input_type not in (
            self.FLIGHT_GEOMETRY,
            self.OUTER_LIMIT_GRB
        ):
            raise QgsProcessingException(
                self.tr(
                    "The selected input geometry type is not valid."
                )
            )

        # ---------------------------------------------------------
        # Validate widths
        # ---------------------------------------------------------

        if not math.isfinite(adjacent_width_km):
            raise QgsProcessingException(
                self.tr(
                    "The adjacent ground area width must be "
                    "a finite number."
                )
            )

        adjacent_width_km = round(
            adjacent_width_km,
            1
        )

        if adjacent_width_km <= 0:
            raise QgsProcessingException(
                self.tr(
                    "The adjacent ground area width "
                    "must be greater than 0."
                )
            )

        if input_type == self.OUTER_LIMIT_GRB:
            # Preserve the GUI values, but do not use them.
            cv_width_m = 0.0
            grb_width_m = 0.0

        else:
            if (
                not math.isfinite(cv_width_m)
                or not math.isfinite(grb_width_m)
            ):
                raise QgsProcessingException(
                    self.tr(
                        "CV and GRB widths must be finite numbers."
                    )
                )

            if cv_width_m < 0:
                raise QgsProcessingException(
                    self.tr(
                        "The Contingency Volume width "
                        "cannot be negative."
                    )
                )

            cv_width_m = round(
                cv_width_m,
                1
            )

            grb_width_m = round(
                grb_width_m,
                1
            )

            if grb_width_m <= 0:
                raise QgsProcessingException(
                    self.tr(
                        "The Ground Risk Buffer width must be "
                        "greater than 0 when processing "
                        "Flight Geometry."
                    )
                )

        adjacent_width_m = (
            adjacent_width_km * 1000.0
        )

        # ---------------------------------------------------------
        # Validate CRS
        # ---------------------------------------------------------

        target_crs = QgsCoordinateReferenceSystem(
            "EPSG:2056"
        )

        if not target_crs.isValid():
            raise QgsProcessingException(
                self.tr(
                    "The target CRS EPSG:2056 could not be loaded."
                )
            )

        if not area_source.sourceCrs().isValid():
            raise QgsProcessingException(
                self.tr(
                    "The input geometry layer has no valid CRS. "
                    "Define the correct source CRS before running "
                    "this algorithm."
                )
            )

        if population_layer.crs() != target_crs:
            raise QgsProcessingException(
                self.tr(
                    "The population density layer must use "
                    "EPSG:2056 (CH1903+ / LV95)."
                )
            )

        feedback.pushInfo(
            self.tr(
                "Target CRS: EPSG:2056 - CH1903+ / LV95."
            )
        )

        # ---------------------------------------------------------
        # Prepare input, respecting selected features
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Preparing the input geometry, respecting "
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
                    "The input geometry could not be prepared."
                )
            )

        if area_layer.featureCount() == 0:
            raise QgsProcessingException(
                self.tr(
                    "The input contains no features. If "
                    "'Selected features only' is enabled, "
                    "select at least one polygon."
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
        # Reproject input
        # ---------------------------------------------------------

        if area_layer.crs() != target_crs:
            feedback.pushInfo(
                self.tr(
                    "Reprojecting the input geometry to EPSG:2056..."
                )
            )

            area_layer = self._run(
                "native:reprojectlayer",
                {
                    "INPUT": area_layer,
                    "TARGET_CRS": target_crs,
                    "OUTPUT": "memory:",
                },
                context,
                feedback
            )

        # ---------------------------------------------------------
        # Remove Z/M values
        # ---------------------------------------------------------

        if (
            QgsWkbTypes.hasZ(area_layer.wkbType())
            or QgsWkbTypes.hasM(area_layer.wkbType())
        ):
            feedback.pushInfo(
                self.tr(
                    "Removing Z and M values..."
                )
            )

            area_layer = self._run(
                "native:dropmzvalues",
                {
                    "INPUT": area_layer,
                    "DROP_Z_VALUES": True,
                    "DROP_M_VALUES": True,
                    "OUTPUT": "memory:",
                },
                context,
                feedback
            )

        # ---------------------------------------------------------
        # Dissolve input polygons
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Merging input polygons..."
            )
        )

        dissolved_area = self._run(
            "native:dissolve",
            {
                "INPUT": area_layer,
                "FIELD": [],
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        # ---------------------------------------------------------
        # Remove interior holes
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Removing interior holes from the merged input area..."
            )
        )

        dissolved_area = self._run(
            "native:deleteholes",
            {
                "INPUT": dissolved_area,
                "MIN_AREA": 0.0,
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        # ---------------------------------------------------------
        # Validate polygon parts
        # ---------------------------------------------------------

        singlepart_area = self._run(
            "native:multiparttosingleparts",
            {
                "INPUT": dissolved_area,
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        polygon_count = 0

        for feature in singlepart_area.getFeatures():
            if feedback.isCanceled():
                return {}

            if self._has_positive_area(feature):
                polygon_count += 1

        if polygon_count == 0:
            raise QgsProcessingException(
                self.tr(
                    "The input does not contain a non-empty "
                    "polygon area."
                )
            )

        if polygon_count > 1:
            raise QgsProcessingException(
                self.tr(
                    "The input contains {} separate polygon parts "
                    "after merging. Provide a single polygon area "
                    "or polygons that merge into one polygon part."
                ).format(
                    polygon_count
                )
            )

        feedback.pushInfo(
            self.tr(
                "Input validation successful: one polygon "
                "part remains after merging."
            )
        )

        # ---------------------------------------------------------
        # Create Outer Limit Ground Risk Buffer
        # ---------------------------------------------------------

        if input_type == self.FLIGHT_GEOMETRY:
            input_type_label = (
                "Flight Geometry"
            )

            if cv_width_m > 0:
                feedback.pushInfo(
                    self.tr(
                        "Creating the Contingency Volume "
                        "with a buffer width of {} m..."
                    ).format(
                        cv_width_m
                    )
                )

                contingency_volume = self._buffer(
                    dissolved_area,
                    cv_width_m,
                    context,
                    feedback
                )

            else:
                feedback.pushInfo(
                    self.tr(
                        "CV width is 0 m. No additional "
                        "Contingency Volume buffer is applied."
                    )
                )

                contingency_volume = dissolved_area

            feedback.pushInfo(
                self.tr(
                    "Creating the Outer Limit Ground Risk Buffer "
                    "with a buffer width of {} m..."
                ).format(
                    grb_width_m
                )
            )

            ovgrb_volume = self._buffer(
                contingency_volume,
                grb_width_m,
                context,
                feedback
            )

            # Use the complete area enclosed by the outer boundary.
            ovgrb_volume = self._run(
                "native:deleteholes",
                {
                    "INPUT": ovgrb_volume,
                    "MIN_AREA": 0.0,
                    "OUTPUT": "memory:",
                },
                context,
                feedback
            )

        else:
            input_type_label = (
                "Outer Limit Ground Risk Buffer"
            )

            ovgrb_volume = dissolved_area

            feedback.pushInfo(
                self.tr(
                    "Using the input as the Outer Limit Ground "
                    "Risk Buffer. CV and GRB widths are ignored."
                )
            )

        # ---------------------------------------------------------
        # Maximum density within Outer Limit GRB
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Selecting population features for the "
                "Outer Limit Ground Risk Buffer..."
            )
        )

        ovgrb_candidates = self._extract_candidates(
            population_layer,
            ovgrb_volume.extent(),
            feedback
        )

        feedback.pushInfo(
            self.tr(
                "Outer Limit GRB candidates: {}"
            ).format(
                ovgrb_candidates.featureCount()
            )
        )

        ovgrb_intersection = self._run(
            "native:intersection",
            {
                "INPUT": ovgrb_candidates,
                "OVERLAY": ovgrb_volume,
                "OVERLAY_FIELDS": [],
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        maximum_density = None

        for feature in ovgrb_intersection.getFeatures():
            if feedback.isCanceled():
                return {}

            if not self._has_positive_area(feature):
                continue

            value = self._valid_density(
                feature[density_field]
            )

            if value is None:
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
                "Creating the Adjacent Area with a width of {} km..."
            ).format(
                adjacent_width_km
            )
        )

        buffered_area = self._buffer(
            ovgrb_volume,
            adjacent_width_m,
            context,
            feedback
        )

        adjacent_ring = self._run(
            "native:difference",
            {
                "INPUT": buffered_area,
                "OVERLAY": ovgrb_volume,
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        # ---------------------------------------------------------
        # Population-density features in Adjacent Area
        # ---------------------------------------------------------

        feedback.pushInfo(
            self.tr(
                "Selecting population features for the Adjacent Area..."
            )
        )

        ring_candidates = self._extract_candidates(
            population_layer,
            adjacent_ring.extent(),
            feedback
        )

        feedback.pushInfo(
            self.tr(
                "Adjacent Area candidates: {}"
            ).format(
                ring_candidates.featureCount()
            )
        )

        ring_intersection = self._run(
            "native:intersection",
            {
                "INPUT": ring_candidates,
                "OVERLAY": adjacent_ring,
                "OVERLAY_FIELDS": [],
                "OUTPUT": "memory:",
            },
            context,
            feedback
        )

        # ---------------------------------------------------------
        # Arithmetic average, not area-weighted
        # ---------------------------------------------------------

        ring_sum = 0.0
        ring_count = 0

        for feature in ring_intersection.getFeatures():
            if feedback.isCanceled():
                return {}

            if not self._has_positive_area(feature):
                continue

            value = self._valid_density(
                feature[density_field]
            )

            if value is None:
                continue

            ring_sum += value
            ring_count += 1

        if ring_count > 0:
            average_density = (
                ring_sum / ring_count
            )
        else:
            average_density = None

        if maximum_density is None:
            feedback.pushWarning(
                self.tr(
                    "No valid population-density values were found "
                    "within the Outer Limit Ground Risk Buffer. "
                    "The maximum density will be NULL."
                )
            )

        if average_density is None:
            feedback.pushWarning(
                self.tr(
                    "No valid population-density values were found "
                    "within the Adjacent Area. "
                    "The average density will be NULL."
                )
            )

        # ---------------------------------------------------------
        # Build output geometry
        # ---------------------------------------------------------

        geometries = []

        for feature in adjacent_ring.getFeatures():
            if feedback.isCanceled():
                return {}

            if self._has_positive_area(feature):
                geometries.append(
                    QgsGeometry(
                        feature.geometry()
                    )
                )

        if not geometries:
            raise QgsProcessingException(
                self.tr(
                    "The Adjacent Area output geometry is empty."
                )
            )

        output_geometry = QgsGeometry.unaryUnion(
            geometries
        )

        if (
            output_geometry.isNull()
            or output_geometry.isEmpty()
        ):
            raise QgsProcessingException(
                self.tr(
                    "The Adjacent Area output geometry "
                    "could not be created."
                )
            )

        output_geometry = output_geometry.makeValid()

        if (
            output_geometry.isNull()
            or output_geometry.isEmpty()
        ):
            raise QgsProcessingException(
                self.tr(
                    "The Adjacent Area output geometry "
                    "could not be made valid."
                )
            )

        if (
            QgsWkbTypes.geometryType(
                output_geometry.wkbType()
            )
            != QgsWkbTypes.PolygonGeometry
        ):
            raise QgsProcessingException(
                self.tr(
                    "The resulting Adjacent Area geometry "
                    "is not a polygon geometry."
                )
            )

        if not output_geometry.convertToMultiType():
            raise QgsProcessingException(
                self.tr(
                    "The Adjacent Area geometry could not "
                    "be converted to a multipolygon."
                )
            )

        output_area_km2 = (
            output_geometry.area() / 1_000_000.0
        )

        # ---------------------------------------------------------
        # Define output fields
        # ---------------------------------------------------------

        
        # Round all numeric output attributes to two decimal places.
        maximum_density = self.round_output_value(maximum_density)
        average_density = self.round_output_value(average_density)

        output_fields = QgsFields()

        output_fields.append(
            QgsField(
                "input_type",
                QVariant.String
            )
        )

        output_fields.append(
            QgsField(
                "cv_width_m",
                QVariant.Double,
                len=20,
                prec=1
            )
        )

        output_fields.append(
            QgsField(
                "grb_width_m",
                QVariant.Double,
                len=20,
                prec=1
            )
        )

        output_fields.append(
            QgsField(
                "area_type",
                QVariant.String
            )
        )

        output_fields.append(
            QgsField(
                "adj_area_width_km",
                QVariant.Double,
                len=20,
                prec=1
            )
        )

        output_fields.append(
            QgsField(
                "max_density_ov_grb_ppl_km2",
                QVariant.Double,
                len=20,
                prec=1
            )
        )

        output_fields.append(
            QgsField(
                "avg_density_adj_area_ppl_km2",
                QVariant.Double,
                len=20,
                prec=1
            )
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
            target_crs
        )

        if sink is None:
            raise QgsProcessingException(
                self.invalidSinkError(
                    parameters,
                    self.OUTPUT
                )
            )

        # ---------------------------------------------------------
        # Write output feature
        # ---------------------------------------------------------

        output_feature = QgsFeature(
            output_fields
        )

        output_feature.setGeometry(
            output_geometry
        )

        #if the input type is OV grb -> these values shall be NULL
        if input_type == self.OUTER_LIMIT_GRB:
            cv_width_attribute = None
            grb_width_attribute = None
        else:
            cv_width_attribute = cv_width_m
            grb_width_attribute = grb_width_m

            
        output_feature.setAttributes(
            [
                input_type_label,
                cv_width_attribute,
                grb_width_attribute,
                "Adjacent Area",
                adjacent_width_km,
                maximum_density,
                average_density
            ]
        )

        if not sink.addFeature(
            output_feature,
            QgsFeatureSink.FastInsert
        ):
            raise QgsProcessingException(
                self.tr(
                    "The output feature could not be written "
                    "to the destination layer."
                )
            )

        feedback.pushInfo(
            self.tr(
                "Population density calculation completed."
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
            "PopulationDensityCalculator",
            string
        )

    def shortHelpString(self):
        return self.tr(
            """
            Calculates the maximum population density within the outer boundary of the Ground Risk Buffer and the average population density within the Adjacent Ground Area.
            <b>Input Geometry Layer:</b> Select a polygon layer. A single polygon or multiple polygons that dissolve into one polygon part are accepted. Interior holes are filled automatically.
            <b>Input Geometry Type:</b>
            <i>Outer Limit Ground Risk Buffer</i>: The input already represents the complete ground area enclosed by the outer boundary of the Ground Risk Buffer. No additional CV or GRB buffer is applied.
            <i>Flight Geometry</i>: The input is first buffered by the Contingency Volume width and then by the Ground Risk Buffer width.
            <b>Contingency Volume width (m):</b> Additional outward buffer distance in metres. A value of 0 applies no CV buffer. Use 0 if the input already represents the Contingency Volume. This field is only shown in Flight Geometry mode.
            <b>Ground Risk Buffer width (m):</b> Additional outward buffer distance in metres, applied to the Contingency Volume. This field is only shown in Flight Geometry mode.
            <b>Population Density Layer (SORA):</b> Download intrinsisches-bodenrisiko_sora_200_2056.gpkg (or intrinsisches-bodenrisiko_sora_100_2056.gpkg according to your procedures) from <a href="https://data.geo.admin.ch/browser/index.html#/collections/ch.bazl.intrinsisches-bodenrisiko_sora/items/intrinsisches-bodenrisiko_sora?.asset=asset-intrinsisches-bodenrisiko_sora_200_2056-gpkg">data.geo.admin.ch</a>, drag and drop it into QGIS, and select it.
            <b>Population density field:</b> Select <code>density_pop_km2</code>.
            <b>Adjacent ground area width (km):</b> Default: 5.0 km. Adjust to your assessment.
            <b>Output Polygon with Density Statistics:</b> The output contains the Adjacent Area ring and all statistics. CV and GRB geometries are intermediate results and are not separate output layers. Keep the result as a temporary layer or save it, for example, to a GeoPackage.
            <b>Check Help Button below for more Information.</b>
            """
        )

    def helpUrl(self):
        help_path = os.path.abspath(
            os.path.join(
                os.path.dirname(__file__),
                "help",
                "calculate_population_density.html"
            )
        )

        return QUrl.fromLocalFile(
            help_path
        ).toString()

    def createInstance(self):
        return PopulationDensityCalculatorAlgorithm()