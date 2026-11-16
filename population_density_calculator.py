# -*- coding: utf-8 -*-

"""
/***************************************************************************
 PopulationDensityCalculator
                                 A QGIS plugin
 Calculates maximum population density within the Outer Limit Ground Risk Buffer 
 and average population density within the adjacent area.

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

from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction

from qgis.core import QgsApplication
from qgis.utils import showPluginHelp

from .population_density_calculator_provider import (
    PopulationDensityCalculatorProvider
)


class PopulationDensityCalculatorPlugin:

    def __init__(self, iface):

        self.iface = iface
        self.provider = None
        self.action = None
        self.help_action = None

    def tr(self, message):

        return QCoreApplication.translate(
            "PopulationDensityCalculator",
            message
        )

    def initGui(self):

        # Register the Processing provider
        self.provider = (
            PopulationDensityCalculatorProvider()
        )

        QgsApplication.processingRegistry().addProvider(
            self.provider
        )

        # Path to the icon in the plugin folder
        icon_path = os.path.join(
            os.path.dirname(__file__),
            "icon.png"
        )

        # Create toolbar/menu action
        self.action = QAction(
            QIcon(icon_path),
            self.tr(
                "Calculate Population Density"
            ),
            self.iface.mainWindow()
        )

        self.action.setObjectName(
            "calculatePopulationDensityAction"
        )

        self.action.setToolTip(
            self.tr(
                "Calculate maximum and average "
                "population density"
            )
        )

        self.action.triggered.connect(
            self.run
        )

        # Add icon to the QGIS Plugins toolbar
        self.iface.addToolBarIcon(
            self.action
        )

        # Add the same action to the Plugins menu
        self.iface.addPluginToMenu(
            self.tr("&SORA Tools"),
            self.action
        )

        self.help_action = QAction(
            self.tr("Population Density Calculator Help"),
            self.iface.mainWindow()
        )

        self.help_action.setObjectName(
            "populationDensityCalculatorHelpAction"
        )

        self.help_action.setToolTip(
            self.tr(
                "Open the Population Density Calculator help"
            )
        )

        self.help_action.triggered.connect(
            self.show_help
        )

        self.iface.pluginHelpMenu().addAction(
            self.help_action
        )

    def run(self):

        processing.execAlgorithmDialog(
            "populationdensitycalculator:"
            "calculate_population_density"
        )
    def show_help(self):

        showPluginHelp(
            packageName="population_density_calculator"
        )

    def unload(self):

        if self.action is not None:

            self.iface.removePluginMenu(
                self.tr("&SORA Tools"),
                self.action
            )

            self.iface.removeToolBarIcon(
                self.action
            )

            self.action = None

        if self.help_action is not None:

            self.iface.pluginHelpMenu().removeAction(
                self.help_action
            )

            self.help_action = None

        if self.provider is not None:

            QgsApplication.processingRegistry().removeProvider(
                self.provider
            )

            self.provider = None