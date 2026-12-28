"""Feste Werte."""

DOMAIN = "strom_pixel"
NAME = "Strom Pixel"
GERAET = "geraet"

CONF_PREIS = "preis"
CONF_NETZ = "netzbezug"
CONF_RAUS = "einspeisung"
CONF_SOLAR = "solar"
CONF_LADEN = "akku_laden"
CONF_ENTLADEN = "akku_entladen"
CONF_GRUND = "grundgebuehr"
CONF_TIBBER = "tibber_vorschau"
CONF_VORSCHAU = "vorschau_sensor"

CONF_SOC = "ladestand"
CONF_KAPAZITAET = "kapazitaet"
CONF_RESERVE = "reserve"
CONF_WIRKUNG = "wirkungsgrad"
CONF_LADELEISTUNG = "ladeleistung"
CONF_MINDEST = "mindestgewinn"

CONF_NAME = "name"
CONF_ENERGIE = "energie"
AKKU = {CONF_RESERVE: 5, CONF_WIRKUNG: 80, CONF_LADELEISTUNG: 1500, CONF_MINDEST: 5}
LOHNT = ["ja", "kaum", "nein", "unbekannt"]
