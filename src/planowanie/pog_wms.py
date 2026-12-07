# -*- coding: utf-8 -*-
from src.utils import check_for_updates
from src.planowanie.pog_common import POGCore, WMS_SERVICES

try:
    import arcpy
except (ImportError, RuntimeError, Exception):
    arcpy = None


class DodajPOGWMSImpl(object):
    """
    Narzędzie do bezpośredniego dodawania oficjalnych ogólnokrajowych usług WMS
    planowania przestrzennego (plany ogólne, MPZP, SUiKZP) do aktywnego projektu ArcGIS Pro.
    """

    def getParameterInfo(self):
        param_wms = arcpy.Parameter(
            displayName="Oficjalna usługa WMS do dodania",
            name="usluga_wms",
            datatype="GPString",
            parameterType="Required",
            direction="Input"
        )
        param_wms.filter.list = list(WMS_SERVICES.keys())
        param_wms.value = "Uchwalone Plany Ogólne Gmin (WMS)"

        return [param_wms]

    def updateParameters(self, parameters):
        pass

    def updateMessages(self, parameters):
        pass

    def execute(self, parameters, messages):
        check_for_updates(messages)

        wms_name = parameters[0].valueAsText or ""
        wms_url = WMS_SERVICES.get(wms_name)

        if not wms_url:
            messages.addErrorMessage("Niepoprawna nazwa usługi WMS.")
            return

        messages.addMessage(f"Dodawanie usługi WMS do aktywnej mapy: {wms_name}...")
        messages.addMessage(f"Adres usługi (GetCapabilities): {wms_url}")

        if POGCore.add_wms_to_map(wms_url, wms_name, messages):
            messages.addMessage("Zakończono pomyślnie!")
