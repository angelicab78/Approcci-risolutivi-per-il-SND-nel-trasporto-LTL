"""
===========================================================================
    Service Network Design - GIS Map Visualizer (Folium)
===========================================================================
Cosa fa questo programma?
1. Schiacciamento del Grafo (Flattening): Gurobi risolve il problema in
   un dominio spazio-temporale (es. MI_12 -> TO_16). Il programma "schiaccia"
   l'asse del tempo e aggrega tutti i movimenti sulla tratta puramente fisica.
2. Calcolo Dinamico della Saturazione (Load Factor): Controlla quanti pallet
   viaggiano su una direttrice e li divide per la portata massima offerta.
3. Node Sizing (Effetto Imbuto): Più merci passano per un Hub, più il suo
   raggio (cerchio rosso) diventa grande, evidenziando i colli di bottiglia.
4. Tracciamento Anomalie: Isola su livelli a comparsa (Layers) i ritardi
   di consegna e i camion che viaggiano vuoti (inefficienze).
5. Track & Trace Interattivo (20% Campione): Estrae casualmente il 20%
   delle spedizioni. Ognuna ha un colore unico, frecce di direzione e un
   interruttore dedicato nel menu a scorrimento per analisi puntuali.


Visual Analytics:
Le autostrade logistiche usano l'AntPath (trattini scorrevoli) per mostrare
il verso di marcia. Il colore (Verde, Arancione, Rosso) indica la saturazione.
===========================================================================
"""

# ---------------------------------------------------------------------------
# NOME FILE: map_visualizer.py
# AUTORE: Angelica Budetti
# DATA: Febbraio 2026
# DESCRIZIONE:
# Generatore di Mappe Geografiche Interattive per Service Network Design.
# Proietta l'output di Gurobi su cartografia reale tramite Folium.
# Supporta Layer Control per filtrare tratte Hub-Hub, Hub-Spoke, Ritardi e Inefficienze.# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------

import json
import folium
from folium import plugins
from branca.element import Template, MacroElement
import os
import math
import sys
import random   #  Serve per campionare il 20% e generare colori
import colorsys   # Serve per generare colori accesi e visibili


# --- IMPOSTAZIONI ---
#CASO_ID = sys.argv[1] if len(sys.argv) > 1 else "32"
CASO_ID = "32"
FILE_ISTANZA = f"istanza_NordItalia_CASO{CASO_ID}.json"
FILE_RISOLUZIONE = f"risoluzione_CASO{CASO_ID}_A.json"
FILE_OUTPUT_HTML = f"Mappa_Rete_CASO{CASO_ID}_A.html"

print(f"--- GENERAZIONE MAPPA LOGISTICA (CASO {CASO_ID}) ---")

# ===========================================================================
# OFFSET PARALLELO (DOPPIA CORSIA)
# ===========================================================================
def calcola_offset_parallelo(lat1, lon1, lat2, lon2, offset_dist=0.03):
    """
    Sposta una linea retta leggermente alla sua 'destra' per creare
    l'effetto doppia corsia se ci sono camion in entrambi i sensi di marcia.
    """
    # 1. Calcolo del vettore di direzione (da Origine a Destinazione)
    dx = lon2 - lon1
    dy = lat2 - lat1

    # 2. Lunghezza del segmento
    lunghezza = math.sqrt(dx ** 2 + dy ** 2)

    if lunghezza == 0:
        return lat1, lon1, lat2, lon2

    # 3. Calcolo del vettore perpendicolare destro (Ruoto di 90 gradi)
    px = dy / lunghezza
    py = -dx / lunghezza

    # 4. Applico l'offset (lo spostamento effettivo sulla mappa)
    # offset_dist è la "larghezza" della corsia
    new_lat1 = lat1 + (py * offset_dist)
    new_lon1 = lon1 + (px * offset_dist)

    new_lat2 = lat2 + (py * offset_dist)
    new_lon2 = lon2 + (px * offset_dist)

    return new_lat1, new_lon1, new_lat2, new_lon2

# Generatore di colori unici ben visibili sulla mappa --->
def genera_colore_distinto(indice, totale):
    # Usa il sistema HSL per distribuire i colori uniformemente sull'arcobaleno
    hue = indice / totale
    saturation = 0.8 + random.random() * 0.2 # 80-100% saturazione (colori vividi)
    lightness = 0.4 + random.random() * 0.2  # 40-60% luminosità (nè troppo chiari né troppo scuri)
    r, g, b = colorsys.hls_to_rgb(hue, lightness, saturation)
    return f'#{int(r*255):02x}{int(g*255):02x}{int(b*255):02x}'

# 1. Caricamento Dati
if not os.path.exists(FILE_RISOLUZIONE):
    print(f"Errore: File {FILE_RISOLUZIONE} non trovato. Lancia prima il solver!")
    exit(1)

with open(FILE_ISTANZA, 'r') as f:
    istanza = json.load(f)
with open(FILE_RISOLUZIONE, 'r') as f:
    risoluzione = json.load(f)

capacita_camion = istanza['fleet_types'][0]['capacita_qty']

# 2. Mappatura dei Nodi (Coordinate)
nodi_db = {}
for n in istanza['nodi']:
    nodi_db[n['id']] = {
        'nome': n['nome'],
        'lat': n['lat'],
        'lon': n['lon'],
        'tipo': n['tipo']
    }

# 3. Aggregazione dei Flussi Fisici e Traffico Nodi
# Gurobi ragiona in nodi spazio-temporali, noi li schiacciamo in archi puramente spaziali
flussi_fisici = {}
for s in risoluzione['servizi_camion_attivati']:
    orig = s['citta_di_partenza']
    dest = s['citta_di_arrivo']
    num_camion = s['numero_camion_assegnati']

    chiave = (orig, dest)
    if chiave not in flussi_fisici:
        flussi_fisici[chiave] = {'camion': 0, 'pallet': 0}
    flussi_fisici[chiave]['camion'] += num_camion

traffico_nodi = {n_id: 0 for n_id in nodi_db}
for m in risoluzione['merci_instradate_percorsi_scelti']:
    qty = m['quantita_in_pallet']
    # Aggiornamento pallet su archi
    for arco in m['sequenza_dettagliata_con_soste']:
        if arco['type'] == 'MOVE':
            chiave = (arco['origin'], arco['destination'])
            if chiave in flussi_fisici:
                flussi_fisici[chiave]['pallet'] += qty

    # Aggiornamento traffico su nodi (Effetto Imbuto)
    for nodo in m['percorso_riassunto_facile_da_leggere']:
        citta = nodo.split('_')[0]
        if citta in traffico_nodi:
            traffico_nodi[citta] += qty

# Trova il traffico massimo per normalizzare le dimensioni delle icone
max_traffico = max(traffico_nodi.values()) if traffico_nodi.values() else 1

# ===========================================================================
# BUSINESS INTELLIGENCE: CAMPIONAMENTO DEL 20% DELLE MERCI (TRACK & TRACE)
# ===========================================================================
tutte_le_merci = risoluzione['merci_instradate_percorsi_scelti']
numero_da_estrarre = max(1, int(len(tutte_le_merci) * 0.20)) # Calcola il 20% (almeno 1)

# Fissiamo il seed in modo che ricaricando la mappa le merci scelte siano sempre le stesse
random.seed(42)
merci_campionate = random.sample(tutte_le_merci, k=numero_da_estrarre)

# Ordiniamo il campione per ID così nel menu a tendina appariranno in ordine alfabetico
merci_campionate = sorted(merci_campionate, key=lambda x: x['id_della_merce'])

# 4. Inizializzazione Mappa (Centro geografico calcolato dinamicamente)
avg_lat = sum(n['lat'] for n in nodi_db.values()) / len(nodi_db)
avg_lon = sum(n['lon'] for n in nodi_db.values()) / len(nodi_db)
mappa = folium.Map(location=[avg_lat, avg_lon], zoom_start=8, tiles='CartoDB positron')

# --- DEFINIZIONE LAYER (FeatureGroups) ---
# Il parametro 'show' decide se il layer è acceso o spento all'avvio della mappa.
layer_nodi_hub = folium.FeatureGroup(name='Nodi: HUB (Dimensioni = Traffico)', show=True)
layer_nodi_spoke = folium.FeatureGroup(name='Nodi: SPOKE', show=True)

# Flussi Camion
layer_tratte_hub_hub = folium.FeatureGroup(name='Tratte: HUB ↔ HUB (Primaria)', show=True)
layer_tratte_hub_spoke = folium.FeatureGroup(name='Tratte: HUB ↔ SPOKE (Secondaria)', show=False)
layer_tratte_spoke_spoke = folium.FeatureGroup(name='Tratte: SPOKE ↔ SPOKE (Anomale)', show=False)

# Layer speciali (spenti di default per non confondere)
layer_ritardi = folium.FeatureGroup(name='Allarmi: Spedizioni in Ritardo', show=False)
layer_inefficienze = folium.FeatureGroup(name='Inefficienze: Tratte < 50% Saturazione', show=False)

# 5. Disegno degli Archi (Tratte Camion)
for (orig, dest), dati in flussi_fisici.items():
    if dati['camion'] == 0:
        continue
    # Coordinate Originali
    lat1, lon1 = nodi_db[orig]['lat'], nodi_db[orig]['lon']
    lat2, lon2 = nodi_db[dest]['lat'], nodi_db[dest]['lon']

    # Spostiamo la linea per creare la doppia corsia
    lat1_off, lon1_off, lat2_off, lon2_off = calcola_offset_parallelo(lat1, lon1, lat2, lon2, offset_dist=0.015)

    capacita_offerta = dati['camion'] * capacita_camion
    saturazione = dati['pallet'] / capacita_offerta if capacita_offerta > 0 else 0

    # Regola Heatmap (Colori Semantici)
    if saturazione > 0.85:
        colore = '#d73027'  # Rosso acceso (Altamente consolidato)
    elif saturazione >= 0.50:
        colore = '#fdae61'  # Arancione (Medio carico)
    else:
        colore = '#1a9850'  # Verde (Viaggio quasi vuoto)

    # Spessore basato sul numero di camion
    spessore = 2 + (dati['camion'] * 1.5)

    # Tooltip Interattivo
    popup_testo = (f"<b>Tratta:</b> {orig} &#10142; {dest}<br>"
                   f"<b>Camion Attivi:</b> {dati['camion']}<br>"
                   f"<b>Pallet Trasportati:</b> {dati['pallet']}<br>"
                   f"<b>Load Factor:</b> {saturazione * 100:.1f}%")

    # Usiamo AntPath per mostrare in che direzione viaggia la merce!
    percorso_animato = plugins.AntPath(
        locations=[(lat1_off, lon1_off), (lat2_off, lon2_off)],
        color=colore,
        weight=spessore,
        tooltip=popup_testo,
        delay=800,  # Velocità di scorrimento delle "formiche"
        dash_array=[10, 20]
    )

    # SMISTAMENTO ARCHI NEI LAYER
    tipo_orig = nodi_db[orig]['tipo']
    tipo_dest = nodi_db[dest]['tipo']

    if tipo_orig == 'HUB' and tipo_dest == 'HUB':
        percorso_animato.add_to(layer_tratte_hub_hub)
    elif tipo_orig == 'SPOKE' and tipo_dest == 'SPOKE':
        percorso_animato.add_to(layer_tratte_spoke_spoke)
    else:
        # Se è mista (HUB-SPOKE o SPOKE-HUB)
        percorso_animato.add_to(layer_tratte_hub_spoke)

    #Aggiunta al layer Inefficienze se la saturazione è bassa
    if saturazione < 0.50:
        plugins.AntPath(
            locations=[(lat1_off, lon1_off), (lat2_off, lon2_off)],
            color='#1a9850',  # Verde
            weight=spessore,
            tooltip=f"<b>INEFFICIENZA</b><br>{popup_testo}",
            delay=800,
            dash_array=[10, 20]
        ).add_to(layer_inefficienze)

# 6. Disegno del Track & Trace Merci (e Allarmi Ritardi)
for idx, m in enumerate(merci_campionate):
    id_merce = m['id_della_merce']
    qty_pallet = m['quantita_in_pallet']
    # 1. Genera un colore eslusivo per questa merce
    colore_merce = genera_colore_distinto(idx, numero_da_estrarre)

    # 2. Crea un FeatureGroup *dedicato* a questa singola merce (spento di default)
    layer_singola_merce = folium.FeatureGroup(
        name=f"<span style='color:{colore_merce};'>📦 Merce {id_merce} ({qty_pallet} PLT)</span>",
        show=False
    )

    # 3. Lo spessore della linea dipende da quanti pallet ha la merce (da 2 a 6 pixel)
    spessore_merce = max(2, min(6, (qty_pallet / 10) * 2))

    # 4. Estrae le coordinate fisiche (aggiungendo un offset per non coprire i camion)
    lista_coordinate_merce = []
    for arco in m['sequenza_dettagliata_con_soste']:
        if arco['type'] == 'MOVE':
            orig = arco['origin']
            dest = arco['destination']

            lat1, lon1 = nodi_db[orig]['lat'], nodi_db[orig]['lon']
            lat2, lon2 = nodi_db[dest]['lat'], nodi_db[dest]['lon']
            # Applichiamo un offset negativo così viaggiano sul lato opposto dell'autostrada rispetto al camion
            lat1_m, lon1_m, lat2_m, lon2_m = calcola_offset_parallelo(lat1, lon1, lat2, lon2, offset_dist=-0.01)

            if not lista_coordinate_merce:
                lista_coordinate_merce.append((lat1_m, lon1_m))
            lista_coordinate_merce.append((lat2_m, lon2_m))

    if len(lista_coordinate_merce) > 1:
        popup_merce = (f"<b>Merce:</b> {id_merce}<br>"
                       f"<b>Pallet:</b> {qty_pallet}<br>"
                       f"<b>Topologia:</b> {m.get('tipo_di_topologia', 'N/A')}<br>"
                       f"<b>Costo:</b> {m['costo_handling_totale_euro']:.2f} €")

        # <--- NUOVO: Usiamo AntPath per indicare il verso di marcia della merce! --->
        plugins.AntPath(
            locations=lista_coordinate_merce,
            color=colore_merce,
            weight=spessore_merce,
            opacity=0.8,
            dash_array=[15, 30],  # Formiche più lunghe e distanziate rispetto a quelle dei camion
            delay=1000,  # Leggermente più lento dei camion
            tooltip=popup_merce
        ).add_to(layer_singola_merce)

    # 5. Aggiunge il layer di questa singola merce alla mappa principale
    layer_singola_merce.add_to(mappa)

# 7. Nodi (Sopra le linee)
for n_id, n_dati in nodi_db.items():
    # Calcolo dinamico del raggio per gli Hub
    # Assicuriamo un raggio minimo (es. 6) e un massimo (es. 25)
    traffico = traffico_nodi.get(n_id, 0)
    raggio_dinamico = 6 + (traffico / max_traffico) * 19 if max_traffico > 0 else 10

    if n_dati['tipo'] == 'HUB':
        # Uso CircleMarker invece di Marker per poter cambiare liberamente la dimensione (radius)
        marcatore = folium.CircleMarker(
            location=[n_dati['lat'], n_dati['lon']],
            radius=raggio_dinamico,
            tooltip=f"HUB: {n_dati['nome']}<br>Traffico Tot: {traffico} pallet",
            color='red', fill=True, fillColor='red', fillOpacity=0.8
        )
        marcatore.add_to(layer_nodi_hub) # Aggiungo al layer Hub
    else:
        marcatore = folium.CircleMarker(
            location=[n_dati['lat'], n_dati['lon']],
            radius=5,
            tooltip=f"Spoke: {n_dati['nome']}<br>Traffico Tot: {traffico} pallet",
            color='#3182bd', fill=True, fillColor='#3182bd', fillOpacity=0.9
        )
        marcatore.add_to(layer_nodi_spoke) # Aggiungo al layer Spoke

# AGGIUNTA DEI LAYER ALLA MAPPA
layer_tratte_hub_hub.add_to(mappa)
layer_tratte_hub_spoke.add_to(mappa)
layer_tratte_spoke_spoke.add_to(mappa)

layer_inefficienze.add_to(mappa)
layer_ritardi.add_to(mappa)

layer_nodi_hub.add_to(mappa)
layer_nodi_spoke.add_to(mappa)

# Attiva il pannello di controllo in alto a destra per i Layer
folium.LayerControl(position='topright', collapsed=False).add_to(mappa)

#INIEZIONE LEGENDA ACCADEMICA (HTML personalizzato)
# La f-string per poter iniettare
# la variabile {CASO_ID} direttamente nel codice HTML della Legenda!

legenda_html = f'''
{{% macro html(this, kwargs) %}}
<div style="
    position: fixed; 
    bottom: 50px; left: 50px; width: 330px; height: 420px; 
    border:2px solid grey; z-index:9999; font-size:13px;
    background-color: white; opacity: 0.95; padding: 10px;
    box-shadow: 3px 3px 5px rgba(0,0,0,0.3); border-radius: 5px;
    font-family: Arial, sans-serif;">

    <h4 style="margin-top: 0; margin-bottom: 5px; color: #333;">
        <b>Rete Logistica - SCENARIO {CASO_ID}</b>
    </h4>
    <i style="font-size: 11px; color: #666;">Service Network Design Optimization</i><br>
    <hr style="margin: 8px 0; border-top: 1px solid #ccc;">

    <b>Nodi Infrastrutturali:</b><br>
    &nbsp; <i class="fa fa-circle" style="color:red; font-size: 16px;"></i> Hub Principale<br>
    &nbsp; <i class="fa fa-circle" style="color:#3182bd; font-size: 10px;"></i> Spoke Periferico<br>
    <i style="font-size: 11px; color: #d73027; margin-left: 10px;">
        * La grandezza del cerchio è proporzionale<br>
        &nbsp;&nbsp;al volume di merce smistata/transitata.
    </i><br><br>

    <b>Linee Camion (Load Factor):</b><br>
    &nbsp; <span style="background:#d73027; width:20px; height:6px; display:inline-block;"></span> Alta (> 85%)<br>
    &nbsp; <span style="background:#fdae61; width:20px; height:6px; display:inline-block;"></span> Media (50% - 85%)<br>
    &nbsp; <span style="background:#1a9850; width:20px; height:6px; display:inline-block;"></span> Bassa (< 50%)<br>
    <i style="font-size: 11px; color: #555; margin-left: 10px;">
        * Lo <b>spessore</b> della linea indica il <br>
        &nbsp;&nbsp;numero di camion su quella tratta.<br>
        * I <b>trattini animati</b> indicano il verso.
    </i><br><br>

    <b>Track & Trace Merci (Campione 20%):</b><br>
    <i style="font-size: 11px; color: #333; margin-left: 10px;">
        * Usa il menu in alto a destra per esplorare<br>
        &nbsp;&nbsp;le singole merci. Ogni merce ha un colore<br>
        &nbsp;&nbsp;univoco e il verso animato.
    </i><br><br>
    
    <b>Allarmi:</b><br>
    &nbsp; <span style="border-bottom: 2px dashed #4a1486; width:20px; display:inline-block;"></span> Ritardo di Consegna<br>
</div>
{{% endmacro %}}
'''
macro = MacroElement()
macro._template = Template(legenda_html)
mappa.get_root().add_child(macro)


# 7. Salvataggio
mappa.save(FILE_OUTPUT_HTML)
print(f"Mappa generata con successo! Apri '{FILE_OUTPUT_HTML}' nel tuo browser.")

