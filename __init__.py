# -*- coding: utf-8 -*-

"""
/***************************************************************************
 PopulationDensityCalculator
                                 A QGIS plugin
 Initializes the plugin and makes it available to QGIS.
 ***************************************************************************/
"""

__author__ = "BAZL"
__date__ = "2026-10-05"
__copyright__ = "(C) 2026 by BAZL"


def classFactory(iface):
    """
    Load the PopulationDensityCalculator plugin.

    :param iface: A QGIS interface instance.
    :type iface: QgsInterface
    """

    from .population_density_calculator import (
        PopulationDensityCalculatorPlugin
    )

    return PopulationDensityCalculatorPlugin(iface)