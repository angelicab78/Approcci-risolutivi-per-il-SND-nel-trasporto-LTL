# ---------------------------------------------------------------------------
# NOME FILE: graph_builder.py
# AUTORE: Angelica Budetti
# DATA: Gennaio 2026
#
# DESCRIZIONE:
# Questo modulo si occupa di trasformare la rete fisica in un Grafo Spazio-Temporale
#
# FUNZIONALITÀ PRINCIPALI:
# 1. Caricamento Istanza: Legge il JSON generato.
# 2. Calcolo Matrice Fisica: Determina distanze e tempi di percorrenza reali,
#    applicando filtri di ammissibilità (es. max driving time).
# 3. Generazione Nodi Espansi: Crea copie dei nodi per ogni istante t,
#    rispettando gli orari di apertura/chiusura.
# 4. Generazione Archi: HOLD - MOVE, in base a regole HUB-HUB (LINEHAUL),
# HUB-SPOKE (OUTBOUND), SPOKE-HUB (INBOUND), SPOKE-SPOKE
# 5. Generazione dei servizi: Crea la lista esplicita dei servizi candidati.
# ---------------------------------------------------------------------------

import json
import math
import os

# --- CONFIGURAZIONE ---

CASO_ID = ("32")

INPUT_FILE = f"istanza_NordItalia_CASO{CASO_ID}.json"
OUTPUT_GRAPH = "grafo_NordItalia.json"                      # Output 1: Grafo completo (per Path Gen)
OUTPUT_SERVICES = "servizi_NordItalia.json"                     # Output 2: Servizi Candidati (per SOLVER)
OUTPUT_DEBUG = "matrice_debug_NordItalia.json"                       # Output 3: Matrici per analisi


TORTUOSITA = 1.29  # Fattore correttivo strada/aria (es. 1.29 è standard letteratura)

# --- PARAMETRI STRATEGICI (Policy Aziendali) ---
# Queste sono regole di business che decidiamo noi, ma si adatteranno agli orari dei nodi.
# Es: Inbound parte da metà giornata fino alla chiusura dello Spoke.
# Es: Outbound arriva tra 1 ora prima e 5 ore dopo l'apertura dello Spoke.

POLICY_INBOUND_START_H = 12      # L'inbound (spoke-hub) può iniziare dalle 12:00
POLICY_OUTBOUND_WINDOW_MIN = -1  # Arrivo accettato da 1h prima dell'apertura (hub-spoke)
POLICY_OUTBOUND_WINDOW_MAX = 5   # Arrivo accettato fino a 5h dopo l'apertura (hub-spoke)


# Orari Linehaul (Hub-Hub): Definiamo le fasce preferenziali
LINEHAUL_NIGHT_START = 21
LINEHAUL_NIGHT_END = 6
LINEHAUL_DAY_SLOTS = [9, 12, 15, 18] # Partenze fisse diurne per garantire frequenza

# ---------------------------------------------------------------------------
# FUNZIONI DI UTILITÀ
# ---------------------------------------------------------------------------

def haversine(lat1, lon1, lat2, lon2):
    """Calcola la distanza ortodromica (in km) tra due punti GPS
    utilizzando la formula dell'Emisenoverso."""
    R = 6371.0  # Raggio della terra in km
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

def get_node_hours(node):
    """Estrae orari apertura/chiusura dal nodo."""
    # Se il nodo è un HUB H24, apertura=0, chiusura=24 (o 0)
    open_h = node.get("apertura_h", 0)
    close_h = node.get("chiusura_h", 24)
    return open_h, close_h

def is_open(ora_corrente, apertura, chiusura):
    """Verifica se un nodo è operativo in base all'ora corrente e ai suoi orari.
    Gestisce i turni che scavallano la mezzanotte (es. 22:00 - 04:00)."""
    ora_norm = ora_corrente % 24  # Normalizza l'ora (es. 26 -> 02:00)

    if apertura < chiusura:
        # Caso Standard (es. 08:00 - 20:00)
        return apertura <= ora_norm < chiusura
    else:
        # Caso Notturno (es. 22:00 - 06:00)
        return ora_norm >= apertura or ora_norm <= chiusura

def is_valid_departure(source_node, dest_node, dep_h, travel_time_h):
    """
    Verifica se una partenza è valida combinando Policy Aziendali (Strategia) e Orari Nodi (Vincoli Fisici).

    ARGOMENTI:
    - source_node (dict): L'intero oggetto nodo di partenza (contiene 'tipo', 'apertura_h', ecc.).
    - dest_node (dict): L'intero oggetto nodo di destinazione.
    - dep_h (int): L'ora di partenza candidata che stiamo analizzando (0..23).
    - travel_time_h (int): La durata totale del viaggio (guida + handling).
    """

    # --- 1. ESTRAZIONE DATI ---
    # Recuperiamo il tipo di nodo (HUB o SPOKE) per decidere quale regola applicare.
    src_type = source_node["tipo"]
    dst_type = dest_node["tipo"]

    # Recuperiamo gli orari di apertura/chiusura specifici dei due nodi.
    # Nota: get_node_hours gestisce i default (es. HUB H24 -> 0-24).
    src_open, src_close = get_node_hours(source_node)
    dst_open, dst_close = get_node_hours(dest_node)

    # Calcoliamo l'ora di arrivo prevista.
    # Usiamo l'operatore modulo (%) 24 perché se parto alle 22 e viaggio 4 ore,
    # arrivo alle 26, che corrisponde alle 02:00 del mattino (26 % 24 = 2).
    arr_h = (dep_h + travel_time_h) % 24

    # ---------------------------------------------------------
    # 1. CASO SPOKE -> HUB (Inbound / Flusso di Ritorno)
    # Obiettivo: Portare la merce all'Hub alla fine della giornata lavorativa dello Spoke.
    # ---------------------------------------------------------
    if src_type == "SPOKE" and dst_type == "HUB":
        # VINCOLO 1 (Strategico): Non far partire camion la mattina presto vuoti o semi-vuoti.
        # Imponiamo che si parta solo dopo una certa ora (es. 12:00 defined in POLICY_INBOUND_START_H).
        policy_ok = (dep_h >= POLICY_INBOUND_START_H)

        # VINCOLO 2 (Operativo): Lo Spoke deve essere aperto per caricare il camion.
        # Usiamo la funzione is_open per verificare che 'dep_h' cada nel turno di lavoro.
        operational_ok = is_open(dep_h, src_open, src_close)

        # Il viaggio è valido se rispetta la policy aziendale E (è operativo O è l'ultimo slot).
        return policy_ok and operational_ok

    # ---------------------------------------------------------
    # 2. CASO HUB -> SPOKE (Outbound / Distribuzione)
    # Obiettivo: Far arrivare la merce allo Spoke in tempo per l'apertura o la distribuzione mattutina.
    # Qui il vincolo non è sulla partenza (l'Hub è H24), ma sull'ARRIVO.
    # ---------------------------------------------------------
    if src_type == "HUB" and dst_type == "SPOKE":
        # Calcoliamo una "Finestra Target" dinamica basata sugli orari dello Spoke di destinazione.
        # Esempio: Se apre alle 08:00, voglio arrivare tra le 07:00 (-1h) e le 13:00 (+5h).
        target_min = (dst_open + POLICY_OUTBOUND_WINDOW_MIN) % 24
        target_max = (dst_open + POLICY_OUTBOUND_WINDOW_MAX) % 24

        # Verifica: L'ora di arrivo (arr_h) cade dentro la finestra ideale?
        # Riutilizziamo la funzione is_open come un generico "controllore di intervallo",
        # passandogli la nostra finestra target invece degli orari di apertura.
        # Questo gestisce automaticamente casi come "finestra target dalle 23:00 alle 04:00".
        return is_open(arr_h, target_min, target_max)

    # ---------------------------------------------------------
    # 3. CASO HUB -> HUB (Linehaul / Lungo Raggio)
    # Obiettivo: Garantire connessioni frequenti ma ottimizzate (Notte + Slot Diurni).
    # ---------------------------------------------------------
    if src_type == "HUB" and dst_type == "HUB":
        # Opzione A: Viaggio Notturno.
        # È considerato "Notte" se l'ora è >= 21:00 OPPURE <= 06:00.
        is_night = (dep_h >= LINEHAUL_NIGHT_START) or (dep_h <= LINEHAUL_NIGHT_END)

        # Opzione B: Slot Diurni Strategici.
        # Invece di permettere partenze ogni ora (che esploderebbe il grafo),
        # permettiamo partenze solo in orari specifici (es. 09, 12, 15, 18) definiti nella lista.
        # L'operatore 'in' verifica se dep_h è presente nella lista.
        is_strategic_day = dep_h in LINEHAUL_DAY_SLOTS

        # Accettiamo se è notte O se è uno slot diurno valido.
        return is_night or is_strategic_day

    # ---------------------------------------------------------
    # 4. CASO SPOKE -> SPOKE (Direct Shipping)
    # Obiettivo: Collegare Spoke direttamente solo se logisticamente sensato (senza Hub).
    # ---------------------------------------------------------
    if src_type == "SPOKE" and dst_type == "SPOKE":
        ## --- MODIFICA O'KELLY ---
        # Blocchiamo tassativamente i viaggi diretti Spoke-Spoke.
        # Questo costringerà il Path Generator a cercare una strada che passi per un HUB.
        return False

    # Se nessuna delle combinazioni sopra è soddisfatta (es. caso imprevisto),
    # scartiamo l'arco per sicurezza.
    return False
# ---------------------------------------------------------------------------
# MAIN BUILDER
# ---------------------------------------------------------------------------
def build_graph():
    print(f"--- COSTRUZIONE GRAFO SPAZIO-TEMPORALE & CSG---")

    # 1. CARICAMENTO DATI
    if not os.path.exists(INPUT_FILE):
        print(f"ERRORE: File {INPUT_FILE} non trovato. Lancia prima il generatore!")
        return
    #altrimenti apro il file in modalità "r" lettura
    with open(INPUT_FILE, 'r') as f:
        data = json.load(f)

    #ci prendiamo il dizionario dei nodi e le impostazioni temporali
    nodi = data["nodi"]
    params = data["parametri_globali"]
    # Assumiamo flotta omogenea, prendiamo il primo veicolo
    flotta_utilizzata = data["fleet_types"][0]

    # Parametri chiave
    ORIZZONTE = params["orizzonte_temporale"]  # 24
    COSTO_HOLD = params["costo_stoccaggio_orario"]  # 0.05

    VELOCITA = flotta_utilizzata["velocita_media_kmh"]  # 60
    COSTO_KM = flotta_utilizzata["costi"]["variabile_km"]  # 1.5
    COSTO_FISSO = flotta_utilizzata["costi"]["fisso_attivazione"]
    COSTO_HANDLING_HUB = flotta_utilizzata["costi"]["handling_hub"]
    COSTO_HANDLING_SPOKE = flotta_utilizzata["costi"]["handling_spoke"]

    regole_autista = flotta_utilizzata.get("regole_autista", {})
    # Recupero il tempo di guida, e se non c'è, scegliamo un parametro abbastanza alto
    # da non crearci problemi
    MAX_DRIVING_TIME = regole_autista.get("max_driving_time_h", 10000)
    DURATA_SOSTA = regole_autista.get("riposo_min_h", 0)

    # Stampa a video dei parametri che verranno utilizzati
    print(f"Parametri: Orizzonte={ORIZZONTE}h, Velocità={VELOCITA}km/h."
          f"Massime ore di guida={MAX_DRIVING_TIME}h, poi obbligo di {DURATA_SOSTA}h di sosta."
          f"Costi: {COSTO_KM}€/km, {COSTO_FISSO}€ fix, Hold {COSTO_HOLD}€/h.")

    # ---------------------------------------------------------
    # 2. CALCOLO MATRICE DEI TEMPI E DISTANZE (Statico)
    # ---------------------------------------------------------
    print("\n[1/4] Calcolo Matrice Distanze e Tempi...")
    travel_matrix = {}  # Chiave: (id_origin, id_dest), Valore: {dist, tempo guida, tempo totale, n pause}
    routes_modified = 0

    for nodo_i in nodi:
        for nodo_j in nodi:
            if nodo_i["id"] == nodo_j["id"]:
                continue

            # Calcolo Distanza
            dist_air = haversine(nodo_i["lat"], nodo_i["lon"], nodo_j["lat"], nodo_j["lon"])
            dist_road = dist_air * TORTUOSITA

            # Calcolo Tempo Puro di Guida approssimato al
            # più piccolo numero intero maggiore o uguale a un dato valore
            tempo_guida = int(math.ceil(dist_road / VELOCITA))

            # GESTIONE SOSTA
            # Se il viaggio supera le ore massime di guida, NON scartiamo l'arco,
            # ma assumiamo che l'autista, terminato un ciclo di guida MAX_DRIVING_TIME
            # si fermi a fare una pausa.

            tempo_totale = tempo_guida
            num_pause = 0
            if tempo_guida > MAX_DRIVING_TIME:
                # L'idea è capire quante pause servono per percorrere un arco.
                # Es: una guida di 17h con pausa ogni 9h: 17/9=1.9 , Serve 1 pausa intera sicura.
                # Es: Guida 20h, Max 9h guida continua, Servono 2 pause intere.
                # Usiamo la divisione intera per capire quante volte sforo il limite
                # (tempo_guida - 1) serve a gestire il caso limite esatto
                num_pause = (tempo_guida - 1) // MAX_DRIVING_TIME

                tempo_extra = num_pause * DURATA_SOSTA
                tempo_totale += tempo_extra
                # Nota:l'arco viene creato lo stesso ma aumentano le ore di percorrenza

                routes_modified += 1

                # Debug logico (opzionale, per capire cosa succede)
                print(f"Tratta {nodo_i['id']}->{nodo_j['id']} ({tempo_guida}h guida): Aggiunte {num_pause} pause. Tot: {tempo_totale}h")
            travel_matrix[(nodo_i["id"], nodo_j["id"])] = {
                "dist_km": round(dist_road, 2),
                "driving_time_h": int(tempo_totale),  # Tempo TOTALE (guida + nanna)
                "pure_drive_h": int(tempo_guida),  # Ci salviamo anche il puro per info
                "stops": int(num_pause)  # Quante volte si è fermato
            }

    print(f" -> Calcolate {len(travel_matrix)} tratte fisiche valide.")
    print(f" -> Di cui {routes_modified} hanno richiesto l'aggiunta di pause notturne.")    # Esempio check

    # Esempio check
    if ("TO", "MI") in travel_matrix:
        ex_tratta = travel_matrix[("TO", "MI")]
        print(
            f" -> Esempio TO-MI: {ex_tratta['dist_km']} km, Totale {ex_tratta['driving_time_h']}h (Pause: {ex_tratta['stops']})")


    # ---------------------------------------------------------
    # 3. GENERAZIONE NODI SPAZIO-TEMPORALI
    # ---------------------------------------------------------
    print("\n[2/4] Generazione Nodi Espansi (Time-Expanded Nodes)...")
    nodi_espansi = []
    active_nodes_map = set()  # Per check veloce esistenza

    # Mappa di comodo per recuperare l'ora dal ID nodo velocemente
    # ci servirà nella fase di generazione dei servizi candidati
    node_id_to_time = {}

    for n in nodi:
        # Recuperiamo orari specifici del nodo
        apertura, chiusura = get_node_hours(n)

        for t in range(ORIZZONTE):
            # FILTRO APERTURA
            if not is_open(t, apertura, chiusura):
                continue  # Il nodo è chiuso a quest'ora, non esiste nel grafo

            # ID Univoco del nodo nel grafo espanso: es. "TO_08"
            node_id = f"{n['id']}_{t:02d}"

            nodi_espansi.append({
                "id_te": node_id,
                "city": n["id"],
                "time": t,
                "type": n["tipo"],
                # Salviamo l'handling specifico qui per comodità
                "handling_min": n.get("handling_min", 60)
            })
            active_nodes_map.add(node_id)
            node_id_to_time[node_id] = t

    print(f" -> Generati {len(nodi_espansi)} nodi operativi (filtrati per orario).")

    # ---------------------------------------------------------
    # 4. GENERAZIONE ARCHI (HOLD & MOVE)
    # ---------------------------------------------------------
    print("\n[3/4] Generazione Archi Dinamici con Filtri Operativi...")
    archi_espansi = []

    # Statistiche di generazione
    stats = {"MOVE": 0, "HOLD": 0, "SKIPPED": 0}

    # Iteriamo solo sui nodi che sono stati appena creati (quindi sono aperti)
    for nodo_current in nodi_espansi:
        city_id = nodo_current["city"]
        t = nodo_current["time"]
        t_id = nodo_current["id_te"]

        # Mappa rapida per accesso ai nodi tramite ID
        node_map = {n["id"]: n for n in nodi}

        # Recuperiamo orari apertura del nodo corrente per calcolare i salti
        # (Li cerchiamo nella lista originale 'nodi' usando l'ID città)
        nodo_info = node_map[city_id]
        apertura_h, _  = get_node_hours(nodo_info)

        # --- A. ARCO DI HOLDING (Stazionamento) ---
        # Collega (City, t) -> (City, t+1)
        t_next = (t + 1) % ORIZZONTE
        target_hold_id = f"{city_id}_{t_next:02d}"


        # Verifica cruciale: Il nodo al tempo t+1 esiste? (È aperto?)
        if target_hold_id in active_nodes_map:
            # CASO 1: Standard (Il magazzino resta aperto nell'ora successiva)
            day_change = 1 if (t + 1) >= ORIZZONTE else 0

            archi_espansi.append({
                "type": "HOLD",
                "source": t_id,
                "target": target_hold_id,
                "cost": COSTO_HOLD,
                "travel_time": 1,
                "day_change": day_change,
                "origin": city_id,
                "destination": city_id
            })
            stats["HOLD"] += 1

        else:
            # CASO 2: Chiusura Imminente, ponte notturno
            # Dobbiamo creare un arco che "salta" fino alla riapertura
            # Target: L'ora di apertura (es. 08:00)
            target_reopen_id = f"{city_id}_{apertura_h:02d}"

            # Calcoliamo quanto dura la sosta notturna
            # Formula: (Ora_Apertura - Ora_Corrente) % 24
            # Es. PC(19) -> PC(08): (8 - 19) % 24 = -11 % 24 = 13 ore.
            durata_sosta = (apertura_h - t) % 24
            if durata_sosta == 0: durata_sosta = 24

            # Se la durata è 0, c'è un errore logico (non dovrebbe succedere se filtrato bene),
            # ma per sicurezza controlliamo che il nodo target esista.
            if target_reopen_id in active_nodes_map and durata_sosta > 0:
                # Calcoliamo se scavalliamo la mezzanotte (quasi sempre sì nei long hold)
                # Se t + durata >= 24, allora cambia giorno
                day_change = 1 if (t + durata_sosta) >= ORIZZONTE else 0

                archi_espansi.append({
                    "type": "HOLD_LONG",  # Diamogli un nome diverso per debug
                    "source": t_id,
                    "target": target_reopen_id,
                    "cost": COSTO_HOLD * durata_sosta,  # Paghi per tutte le ore di sosta
                    "travel_time": durata_sosta,
                    "day_change": day_change,
                    "origin": city_id,
                    "destination": city_id
                })
                stats["HOLD"] += 1

        # --- B. ARCHI DI MOVIMENTO (Viaggio) ---
        # Iteriamo su tutte le destinazioni possibili
        for target_city in nodi:
            dest_id = target_city["id"]
            if dest_id == city_id: continue

            # Recupera dati viaggio
            trip = travel_matrix.get((city_id, dest_id))
            if not trip: continue  # Tratta non valida o scartata

            # Calcolo Durata Totale (Guida + Handling Specifico Nodo Partenza)
            handling_time_min = nodo_current["handling_min"]
            handling_slots = int(math.ceil(handling_time_min / 60) ) # Arrotondamento eccesso

            durata_totale = trip["driving_time_h"] + handling_slots

            # --- FILTRO INTELLIGENTE (La parte nuova) ---
            # Chiediamo alla funzione se questa partenza è sensata
            if not is_valid_departure(nodo_info , target_city, t, durata_totale):
                stats["SKIPPED"] += 1
                continue  # Salta l'arco, non lo generare

            # Se valido, calcoliamo il target
            t_arr_abs = t + durata_totale
            t_arr_norm = t_arr_abs % ORIZZONTE
            target_move_id = f"{dest_id}_{t_arr_norm:02d}"

            # Verifica finale: Il nodo di destinazione è aperto all'ora di arrivo?
            # Se arrivo mentre è chiuso, l'arco non è valido (o dovrebbe puntare all'apertura)
            # Con le nostre regole is_valid_departure, dovremmo arrivare quasi sempre in orario,
            # ma facciamo un check di sicurezza.

            # Nota: Per gli spoke chiusi di notte, l'arrivo potrebbe essere accettato
            # se c'è un servizio di "drop-off" notturno, ma per semplicità richiediamo nodo attivo.
            if target_move_id in active_nodes_map:
                day_change = 1 if t_arr_abs >= ORIZZONTE else 0

                # Calcolo Costo Totale Arco Reale
                # Costo = SOLO Attivazione + Km.
                # L'handling (magazzinieri) è stato rimosso da qui perché si paga "a pallet"
                costo_reale = COSTO_FISSO + (trip["dist_km"] * COSTO_KM)


                # Calcolo Costo "TRUCCATO" (Bias per Dijkstra)
                # Applichiamo lo sconto Alpha (0.8) SOLO se è Hub -> Hub
                is_linehaul = (nodo_info["tipo"] == "HUB" and target_city["tipo"] == "HUB")

                if is_linehaul:
                    costo_bias = costo_reale * 0.8  # SCONTO 20%
                else:
                    costo_bias = costo_reale  # Prezzo pieno per gli altri

                archi_espansi.append({
                    "type": "MOVE",
                    "source": t_id,
                    "target": target_move_id,
                    "cost": round(costo_bias, 2),  # <--- Questo lo usa Dijkstra
                    "true_cost": round(costo_reale, 2), # <--- Questo lo usiamo alla fine!
                    "travel_time": durata_totale,
                    "day_change": day_change,
                    "origin": city_id,
                    "destination": dest_id,
                    # Metadata extra
                    "km": trip["dist_km"],
                    "pure_drive": trip["pure_drive_h"]
                })
                stats["MOVE"] += 1
            else:
                # Arrivo a magazzino chiuso -> Scartato (o gestire come attesa esterna)
                stats["SKIPPED"] += 1


    # ---------------------------------------------------------
    # 5. ESTRAZIONE ESPLICITA SERVIZI (CSG - Modulo 1)
    # ---------------------------------------------------------
    print("\n[4/4] Estrazione Servizi Candidati (Candidate Services)...")
    services = []
    service_counter = 1

    for arc in archi_espansi:
        if arc["type"] == "MOVE":
            # Creiamo l'oggetto "Servizio" per il solver
            # Recuperiamo l'ora esatta di partenza dal nodo sorgente
            dep_time = node_id_to_time.get(arc["source"], 0)

            #--- NUOVA FEATURE: ETICHETTATURA LOGISTICA (Tipo Flusso) ---
            # Identifichiamo di che tipo di viaggio si tratta guardando i tipi di nodo
            tipo_src = node_map[arc["origin"]]["tipo"]
            tipo_dst = node_map[arc["destination"]]["tipo"]

            if tipo_src == "HUB" and tipo_dst == "HUB":
                tipo_flusso = "LINEHAUL"
            elif tipo_src == "SPOKE" and tipo_dst == "HUB":
                tipo_flusso = "INBOUND"
            elif tipo_src == "HUB" and tipo_dst == "SPOKE":
                tipo_flusso = "OUTBOUND"
            else:
                tipo_flusso = "DIRECT_SPOKE"

            service = {
                "id": f"S_{service_counter:04d}_{arc['origin']}{arc['destination']}",
                "tipo_flusso": tipo_flusso,  # Aggiungiamo l'etichetta  per le analisi
                "origin": arc["origin"],
                "destination": arc["destination"],
                "dep_time": dep_time,
                "arr_time": (dep_time + arc["travel_time"]) % ORIZZONTE,
                "duration_h": arc["travel_time"],
                # Se esiste 'true_cost' usalo, altrimenti usa 'cost' (fallback per sicurezza)
                "cost_activation": arc.get("true_cost", arc["cost"]), # Costo di attivazione PURIFICATO
                "km": arc["km"],
                # Riferimento all'arco nel grafo (per mappare i flussi dopo)
                "graph_arc_source": arc["source"],
                "graph_arc_target": arc["target"]
            }

            services.append(service)
            service_counter += 1

    print(f" -> Estratti {len(services)} servizi candidati unici.")
    # ---------------------------------------------------------
    # 6. OUTPUT E STATISTICHE AVANZATE (QUALITY CHECK)
    # ---------------------------------------------------------
    print("-" * 60)
    print("COSTRUZIONE GRAFO COMPLETATA")

    # Calcolo metriche
    n_overnight = sum(1 for a in archi_espansi if a["day_change"] == 1)

    costi_move = [a.get("true_cost", a["cost"]) for a in archi_espansi if a["type"] == "MOVE"]
    avg_cost = sum(costi_move) / len(costi_move) if costi_move else 0

    tempi_move = [a["travel_time"] for a in archi_espansi if a["type"] == "MOVE"]
    max_time = max(tempi_move) if tempi_move else 0

    print("-" * 40)
    print(f"REPORT GRAFO GENERATO")
    print(f"NODI SPAZIO-TEMPORALI: {len(nodi_espansi)}")
    print(f"ARCHI TOTALI:          {len(archi_espansi)}")
    print(f"HOLD (Attese):      {stats['HOLD']}")
    print(f"MOVE (Viaggi):      {stats['MOVE']}")
    print(f"SKIPPED (Filtrati): {stats['SKIPPED']}")
    print(
        f"(Efficienza Filtro: {stats['SKIPPED'] / (stats['MOVE'] + stats['SKIPPED']) * 100:.1f}% di viaggi inutili rimossi)")

    print(f"\nDETTAGLI VIAGGI:")
    print(f"Costo Medio:        {avg_cost:.2f} €")
    print(f"Durata Max:         {max_time} h")
    print(f"Viaggi 'Overnight': {n_overnight}")

    # Check Integrità (Dead Ends)
    source_nodes = set(a["source"] for a in archi_espansi)
    all_node_ids = set(n["id_te"] for n in nodi_espansi)
    dead_ends = all_node_ids - source_nodes

    # Rimuoviamo l'ultimo istante temporale dai dead ends (è fisiologico che t=23 punti a t=0)
    # In un grafo ciclico, non dovrebbero esserci dead ends veri.
    if dead_ends:
        print(f"\n[WARNING] Trovati {len(dead_ends)} nodi senza uscita (possibili errori di connessione).")
        print(f"          Esempi: {list(dead_ends)[:3]}")
    else:
        print(f"\n[OK] Integrità Grafo Verificata: Nessun nodo isolato.")

    # --- Creazione dell'Oggetto DEBUG (Metadati, Nodi e Matrice) ---
    debug_data = {
        "metadata": {
            "orizzonte_h": ORIZZONTE,
            "tortuosita_applicata": TORTUOSITA,
            "regole_applicate": {
                "inbound_start": POLICY_INBOUND_START_H,
                "outbound_windows": f"{POLICY_OUTBOUND_WINDOW_MIN}h to +{POLICY_OUTBOUND_WINDOW_MAX}h",
                "linehaul_rules": f"Notte {LINEHAUL_NIGHT_START}:00-{LINEHAUL_NIGHT_END}:00 | Diurno slot fissi: {LINEHAUL_DAY_SLOTS}"            }
        },
        "statistiche_generazione": {
            "nodi_spazio_temporali_creati": len(nodi_espansi),
            "totale_archi_generati": len(archi_espansi),
            "dettaglio_archi": {
                "viaggi_effettivi_MOVE": stats["MOVE"],
                "attese_in_magazzino_HOLD": stats["HOLD"],
                "viaggi_scartati_dai_filtri_SKIPPED": stats["SKIPPED"]
            },
            "servizi_candidati_estratti": len(services),
            "costo_medio_viaggi_euro": round(avg_cost, 2),
            "viaggi_overnight": n_overnight
        },
        "nodi_fisici_base": nodi,  # Aggiungiamo le città base con le loro coordinate!
        "nodi_spazio_temporali": nodi_espansi,
        "matrice_distanze_reali": [{"da": k[0], "a": k[1], "info": v} for k, v in travel_matrix.items()]
    }

    # Salvataggio File
    print("\nScrittura file su disco...")

    with open(OUTPUT_GRAPH, "w") as f:
        json.dump(archi_espansi, f, indent=2)
    print(f" -> Grafo salvato in: {OUTPUT_GRAPH}")

    with open(OUTPUT_SERVICES, "w") as f:
        json.dump(services, f, indent=2)
    print(f" -> Servizi salvati in: {OUTPUT_SERVICES}")

    with open(OUTPUT_DEBUG, "w") as f:
        json.dump(debug_data, f, indent=2)
    print(f" -> Matrice e Dati Nodi in: {OUTPUT_DEBUG}")

    print("\nPROCESSO COMPLETATO CON SUCCESSO.")


if __name__ == "__main__":
    build_graph()