# ---------------------------------------------------------------------------
# NOME FILE: instance_generator.py
# AUTORE: A. Budetti
# DATA: Gennaio 2026
#
# DESCRIZIONE:
# Questo script ha lo scopo di generare un'istanza di test valida per il solver di ottimizzazione,
# simulando uno scenario operativo nel Nord Italia.
#
# 1. Vengono caricati i nodi (Hub & Spoke) con coordinate ISTAT reali.
# 2. Vengono generate le commodities tramite permutazione delle coppie O-D
#    assegnazione casuale dei volumi di carico [5-20 pallet].
#    Vengono generati i veicoli in caso di flotta finita
# 3. Esportazione in formato JSON standardizzato.
# ---------------------------------------------------------------------------

import json                    # Serve per salvare i dati nel file .json
import itertools               # Serve per calcolare le coppie di città (Permutazioni TO->MI, MI->TO...)
import random
from datetime import datetime  # Serve per scrivere la data odierna nel file (data_creazione)

# Inizio

# Definiscono i parametri fissi dello script.
CASO_ID = ("300")

FILENAME_OUTPUT = f"istanza_NordItalia_CASO{CASO_ID}.json"  # Nome del file in output
SEED_123= 123  # "Seme" per la generazione casuale. Fissato, Python genererà sempre
                   # la stessa sequenza di numeri casuali.

def get_template_data():
    """Funzione che costruisce e restituisce lo scheletro del JSON."""

    return {
        "file_data": {
            "id_istanza": "istanza_NordItalia",  # ID univoco per tracciare l'esperimento
            "descrizione": " Scenario base : Granularita 1 h , Flotta infinita",
            "autore": "Angelica Budetti",
            "data_creazione": datetime.now().strftime("%d-%m-%Y")
            # datetime.now() prende l'ora attuale del PC
            # e .strftime converte l'ora in una stringa leggibile "Giorno-mese-anno"

        },
        "parametri_globali": {
            "orizzonte_temporale": 24,     # Per la settimana mettere 168 (24*7)
            "time_step_minuti": 60,

            "max_veicoli_disponibili": -1,    # -1 = Infinita, >0 = Finita (es. 50)
            "ritorno_obbligatorio": False,  # True: end_node=start_node, False: end_node=NULL

            "penalita_ritardo_unitario": 1000,
            "costo_stoccaggio_orario": 0.05,

            # Parametri per Path Generation
            "max_hubs_visitabili": 2,
            "tolleranza_ritardo_h": 0,
            "num_percorsi_da_generare": 20
        },
        "fleet_types": [
            {
                "id_veicolo": "veicolon1",
                "descrizione": "Tipo di veicolo n1",
                "capacita_qty": 33,
                "velocita_media_kmh": 60.0,
                "costi": {
                    "fisso_attivazione": 300.0,
                    "variabile_km": 1.5,
                    "handling_hub": 5.0,
                    "handling_spoke": 15.0
                },
                "regole_autista": {
                    "max_driving_time_h": 9,
                    "riposo_min_h": 11
                }
            }
        ]
    }

def get_nodi_nord_italia():
    """Restituisce i 16 nodi (4 Hub + 12 Spoke) con coordinate reali ISTAT."""
    lista_base = [
        # --- HUB ---
        {"id": "MI", "nome": "Milano", "tipo": "HUB", "lat": 45.4666470, "lon": 9.1906475},
        {"id": "TO", "nome": "Torino", "tipo": "HUB", "lat": 45.0677551, "lon": 7.6824892},
        {"id": "BO", "nome": "Bologna", "tipo": "HUB", "lat": 44.4936714, "lon": 11.3430347},
        {"id": "VR", "nome": "Verona", "tipo": "HUB", "lat": 45.4384958, "lon": 10.9924122},

        # --- SPOKE ---
        {"id": "AL", "nome": "Alessandria", "tipo": "SPOKE", "lat": 44.9133446, "lon": 8.6141381},
        {"id": "CN", "nome": "Cuneo", "tipo": "SPOKE", "lat": 44.3895470, "lon": 7.5478441},
        {"id": "NO", "nome": "Novara", "tipo": "SPOKE", "lat": 45.4464522, "lon": 8.6195797},
        {"id": "BS", "nome": "Brescia", "tipo": "SPOKE", "lat": 45.5399384, "lon": 10.2204907},
        {"id": "PV", "nome": "Pavia", "tipo": "SPOKE", "lat": 45.1864115, "lon": 9.1557007},
        {"id": "PD", "nome": "Padova", "tipo": "SPOKE", "lat": 45.4079674, "lon": 11.8858666},
        {"id": "VI", "nome": "Vicenza", "tipo": "SPOKE", "lat": 45.5471917, "lon": 11.5496467},
        {"id": "TV", "nome": "Treviso", "tipo": "SPOKE", "lat": 45.6668894, "lon": 12.2435759},
        {"id": "PR", "nome": "Parma", "tipo": "SPOKE", "lat": 44.8013677, "lon": 10.3280833},
        {"id": "FE", "nome": "Ferrara", "tipo": "SPOKE", "lat": 44.8359858, "lon": 11.6186711},
        {"id": "RA", "nome": "Ravenna", "tipo": "SPOKE", "lat": 44.4177651, "lon": 12.1994276},
        {"id": "PC", "nome": "Piacenza", "tipo": "SPOKE", "lat": 45.0519613, "lon": 9.6926721}
    ]
    # Inseriamo nei nodi il tempo di handling e un orario di apertura e chiusura,
    # per il momento generici ma sarà sempre possibile modificarli
    for nodo in lista_base:
        if nodo["tipo"] == "HUB":
            # Hub: Veloci (30 min) e Sempre Aperti (0-24)
            nodo["handling_min"] = 30
            nodo["apertura_h"] = 0
            nodo["chiusura_h"] = 24
        else:
            # Spoke: Lenti (90 min) e Orario Diurno (8-20)
            nodo["handling_min"] = 90
            nodo["apertura_h"] = 8
            nodo["chiusura_h"] = 20

    return lista_base


def genera_veicoli(nodi, tipo_veicolo_id, max_veicoli_totali, obbligo_ritorno):
    """ Genera la lista fisica dei camion.
    - Se max_veicoli_totali == -1 (Flotta Infinita) -> Restituisce []
    - Se max_veicoli_totali > 0 (Flotta Finita) -> Distribuisce i veicoli sugli HUB
    - Gestisce 'end_node' in base a 'obbligo_ritorno'.
    """

    veicoli = []

    # CASO FLOTTA INFINITA
    if max_veicoli_totali == -1:
        return veicoli  # Lista vuota,

    # CASO FLOTTA FINITA: Distribuzione sugli HUB
    hubs = [n for n in nodi if n["tipo"] == "HUB"]
    num_hubs = len(hubs)

    if num_hubs == 0:
        return []  # Sicurezza

    # Calcolo quanti veicoli vanno in ogni hub (divisione con resto)
    base_per_hub = max_veicoli_totali // num_hubs
    resto = max_veicoli_totali % num_hubs

    veicolo_counter = 1

    for i, hub in enumerate(hubs):
        # Assegna la base, più 1 se siamo nei primi 'resto' hub
        # esempio ho 10 veicoli e 3 hub, vengono asseganti 3 veicoli ai 3 hub, e il resto ai primi hub
        # molto casuale non conoscendo i veicoli
        qty_da_assegnare = base_per_hub + (1 if i < resto else 0)

        for _ in range(qty_da_assegnare):
            # LOGICA RITORNO
            # Se True: deve tornare al nodo iniziale. Se False: è libero (None/Null)
            nodo_fine = hub["id"] if obbligo_ritorno else None

            veicolo = {
                "id": f"V_{hub['id']}_{veicolo_counter:02d}",
                "type_ref": tipo_veicolo_id,
                "start_node": hub["id"],
                "end_node": nodo_fine
                # None in python corrisponde a null nel JSON
            }
            veicoli.append(veicolo)
            veicolo_counter += 1

    return veicoli
def genera_commodities(nodi, orizzonte):
    """
    Genera le richieste di trasporto (Commodities) K attraverso
    la permutazione completa della matrice Origine-Destinazione (O-D).
    Richiede in input i nodi
    In output ci restituice una lista di dizionari, dove ogni oggetto rappresenta una tupla di spedizione k.
    """
    # =====================================================================
    # METODO 1: PERMUTAZIONE COMPLETA (MAX 240 MERCI)
    # =====================================================================
    """
    # Inizializzazione delle commodities
    commodities = [] #lista vuota
    count = 1

    for origin, dest in itertools.permutations(nodi, 2):
        # itertools.permutations è ottimizzato per iterare su tutte le coppie possibili (i,j)
        # esclude automaticamente i==j

        # Genera il volume(q_k) secondo una Distribuzione Uniforme Discreta nell'intervallo [5, 20].
        q_k = random.randint(5, 20)

        commodity = {
            "id": f"K_{count:03d}",            # ID univoco formattato (es. K_001)
            "origin_node": origin["id"],       #prendo id dell'origine
            "dest_node": dest["id"],
            "quantity": q_k,
            "release_time": 12,  # Per ora fisso a 12
            "due_date_time": 36  # Termine consegna
                # l'ho fissato come: Ora di Ritiro + (24 ore * Numero di Giorni)
                # Per ora chiedo alla merce di arrivare entro 24 ore, quindi 1 giorno
        }

        commodities.append(commodity)
        count += 1

    return commodities
    """

    # =====================================================================
    # METODO 2: DESTINAZIONI LIMITATE
    # =====================================================================

    """
    commodities = []
    count = 1

    # Quante destinazioni casuali vogliamo per ogni nodo origine?
    NUM_DESTINAZIONI_PER_ORIGINE = 10

    for origin in nodi:
        # 1. Filtriamo la lista dei nodi per trovare tutti i possibili destinatari
        # (Tutti i nodi tranne se stesso)
        possibili_destinazioni = [n for n in nodi if n["id"] != origin["id"]]

        # 2. Selezioniamo casualmente n nodi dalla lista
        # random.sample estrae elementi unici senza ripetizioni
        # min() serve per sicurezza nel caso avessi un grafo con meno di n+1 nodi
        target_count = min(NUM_DESTINAZIONI_PER_ORIGINE, len(possibili_destinazioni))
        destinazioni_scelte = random.sample(possibili_destinazioni, target_count)

        # 3. Creiamo le commodities per le destinazioni estratte
        for dest in destinazioni_scelte:
            # Generazione quantità casuale (es. tra 5 e 20 pallet)
            q_k = random.randint(5, 20)

            commodity = {
                "id": f"K_{count:03d}",  # ID univoco formattato (es. K_001)
                "origin_node": origin["id"],  # ID Origine (es. MI)
                "dest_node": dest["id"],  # ID Destinazione (es. TO)
                "quantity": q_k,
                "release_time": 12,  # Per ora fisso a 12
                "due_date_time": 36  # Termine consegna
                # l'ho fissato come: Ora di Ritiro + (24 ore * Numero di Giorni)
                # Per ora chiedo alla merce di arrivare entro 24 ore, quindi 1 giorno
            }

            commodities.append(commodity)
            count += 1

    return commodities

    """
    # =====================================================================
    # METODO 3 : COPERTURA BASE + ECCEDENZA SUGLI SPOKE
    # Assicura le prime 240 e poi genera doppioni originati dalle province.
    # =====================================================================
    commodities = []
    count = 1

    # QUI INSERISCI QUANTE SPEDIZIONI VUOI!
    num_spedizioni_richieste = 300

    # --- FASE 1: Genera le tratte base (tutte le combinazioni possibili) ---
    tutte_le_coppie = list(itertools.permutations(nodi, 2))

    # Limita al numero richiesto nel caso tu inserisca un numero minore di 240
    coppie_base = tutte_le_coppie[:min(num_spedizioni_richieste, len(tutte_le_coppie))]

    for origin, dest in coppie_base:
        q_k = random.randint(5, 20)
        commodity = {
            "id": f"K_{count:03d}",
            "origin_node": origin["id"],
            "dest_node": dest["id"],
            "quantity": q_k,
            "release_time": 12,
            "due_date_time": 36
        }
        commodities.append(commodity)
        count += 1

    # --- FASE 2: Genera merci EXTRA solo dagli SPOKE ---
    merci_mancanti = num_spedizioni_richieste - len(commodities)

    if merci_mancanti > 0:
        # Crea una lista contenente SOLO i nodi definiti come "SPOKE"
        nodi_spoke = [n for n in nodi if n["tipo"] == "SPOKE"]

        for _ in range(merci_mancanti):
            # 1. Estrai un'origine a caso pescando ESCLUSIVAMENTE dagli Spoke
            origin = random.choice(nodi_spoke)

            # 2. Scegli una destinazione casuale tra TUTTI i nodi (ovviamente diversa dall'origine)
            possibili_destinazioni = [n for n in nodi if n["id"] != origin["id"]]
            dest = random.choice(possibili_destinazioni)

            q_k = random.randint(5, 20)
            commodity = {
                "id": f"K_{count:03d}",  # Numerazione che continua da dove si era fermata
                "origin_node": origin["id"],
                "dest_node": dest["id"],
                "quantity": q_k,
                "release_time": 12,
                "due_date_time": 36
            }
            commodities.append(commodity)
            count += 1

    return commodities

#crea l'istanza

def main():
    """ Il main è definito da 4 fasi:
    1. Inizializzazione generatore numeri casuali.
    2. Recupero dati statici e topologici.
    3. Generazione dei veicoli e del carico (Commodities).
    4. Assemblaggio e salvataggio su disco (JSON).
    """
    print("--- INIZIO GENERAZIONE ISTANZA ---")

    # 1. Impostiamo il seme del generatore randomico, affinche ogni esecuzione
    # produca lo stesso output, utile in caso di validazione scientifica dei risultati.
    random.seed(SEED_123)

    # 2.Recuperiamo i Dati caricando lo scheletro del JSON e i Nodi Hub & Spoke
    data = get_template_data()
    nodi = get_nodi_nord_italia()
    data["nodi"] = nodi

    # Recuperiamo parametri globali per guidare la logica
    params = data["parametri_globali"]
    max_veicoli = params["max_veicoli_disponibili"]
    orizzonte = params["orizzonte_temporale"]
    ritorno_obb = params["ritorno_obbligatorio"]
    num_paths = params["num_percorsi_da_generare"]

    # 3.Creiamo Veicoli e
    # le richieste di trasporto basandoci sulle permutazioni della rete caricata al passo precedente.
    id_tipo_camion = data["fleet_types"][0]["id_veicolo"] #abbiamo solo un tipo di veicolo
    vehicles_list = genera_veicoli(nodi, id_tipo_camion, max_veicoli, ritorno_obb)
    commodities = genera_commodities(nodi, orizzonte)

    # 4.Popoliamo il dizionario principale con i veicoli e le commodities generate.
    # Questo oggetto 'data' rappresenta ora l'istanza completa in memoria.
    data["commodities"] = commodities
    data["vehicles"] = vehicles_list

    # Stampiamo metriche sintetiche per verificare la correttezza dimensionale dell'istanza.
    print(f" -> Scenario: {'FLOTTA INFINITA' if max_veicoli == -1 else f'FLOTTA FINITA ({max_veicoli} mezzi)'}")
    print(f"Nodi caricati nel grafo: {len(nodi)}")
    print(f"Commodities generate (Coppie O-D): {len(commodities)}")
    print(f"Esempio prima commodity generata: {commodities[0]}")
    print(f"Esempio decima commodity generata: {commodities[9]}")

    print(f"Veicoli Generati: {len(vehicles_list)}")
    print(f"Parametri Path Generation: Max Hubs={params['max_hubs_visitabili']}, K-Paths={num_paths}")

    # 5.Apriamo il file in modalità scrittura ('w').
    # Utilizziamo 'with' per garantire la chiusura sicura del file.
    # json.dump converte l'oggetto Python (dict) in stringa JSON formattata (indent=4).
    with open(FILENAME_OUTPUT, 'w') as f:
        json.dump(data, f, indent=4)

    print(f"--- SUCCESS: FILE SALVATO CORRETTAMENTE IN: {FILENAME_OUTPUT} ---")

if __name__ == "__main__":
    main()