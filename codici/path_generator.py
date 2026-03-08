# ---------------------------------------------------------------------------
# NOME FILE: path_generator.py
# AUTORE: Angelica Budetti
# DATA: Febbraio 2026
#
# DESCRIZIONE:
# Modulo di generazione dei percorsi candidati (Candidate Path Generation) per
# il Service Network Design (PFLP-TS).
#
# OBIETTIVO:
# Dato il Grafo Spazio-Temporale e le Commodities, genera per ciascuna merce 'k'
# un set di percorsi ammissibili P(k) da passare al risolutore matematico.
#
# ALGORITMO:
# VERSIONE: 5
# (Dijkstra Best-First & Flexible Start & Absolute Time & Handling Awareness & Smart Filtering)#
#
# VINCOLI GESTITI:
# 1. Finestra Temporale: Release Time <= Arrivo <= Due Date (+ Tolleranza).
# 2. Topologia: Numero massimo di hub intermedi visitabili (max_hubs).
# 3. K-Shortest: Seleziona solo i migliori 's' percorsi basati su costo e tempo.
#
# IMPLEMENTAZIONI CHIAVE (Paper O'Kelly):
# 1. CUTOFF COSTO: Scarta percorsi che costano > 20% rispetto al Best Path.
# 2. NO SPOKE TRANSIT: Uno Spoke non può mai essere un nodo intermedio.
# 3. O'KELLY TOPOLOGY: Classifica i percorsi in Diretti, 1-Stop, 2-Stop.
# 4. HANDLING AWARENESS: Penalizza i troppi stop se non giustificati dal costo.
# ---------------------------------------------------------------------------
import json
import os
import sys
import time
from collections import defaultdict
import heapq  # FONDAMENTALE per trovare subito i percorsi migliori

# --- CONFIGURAZIONE FILE DI INPUT/OUTPUT ---

CASO_ID = ("300")

FILE_ISTANZA = f"istanza_NordItalia_CASO{CASO_ID}.json"         #varia
FILE_GRAFO = "grafo_NordItalia.json"


FILE_OUTPUT = f"percorsi_candidati_CASO{CASO_ID}.json"          #varia

class PathGenerator:
    """
    Classe responsabile della logica di ricerca dei percorsi su rete spazio-temporale.
    Incapsula la logica di attraversamento del grafo e verifica dei vincoli.
    """

    def __init__(self, instance_data, graph_data):
        """
        Inizializza il generatore caricando parametri e struttura del grafo.
        Args:
            instance_data (dict): Dati delle commodities e parametri globali.
            graph_data (lista): lista archi del grafo spazio-temporale.
        """
        self.instance = instance_data
        self.graph_edges = graph_data


        # --- CARICAMENTO PARAMETRI ---
        # Recupero i parametri globali dal JSON. Uso .get() per sicurezza (valori di default).
        params = self.instance.get("parametri_globali", {})
        self.TARGET_PATHS = params.get("num_percorsi_da_generare", 20)  # Quanti ne salviamo alla fine
        self.MAX_INTERMEDIATE_STOPS = params.get("max_hubs_visitabili", 2)
        self.TOLERANCE = params.get("tolleranza_ritardo_h", 0)
        self.HORIZON = params.get("orizzonte_temporale", 24)

        # Salvo quanto costa muovere un pallet in un HUB (es. 5€)
        self.COST_HAND_HUB = self.instance['fleet_types'][0]['costi']['handling_hub']
        # Salvo quanto costa muovere un pallet in uno SPOKE (es. 15€)
        self.COST_HAND_SPOKE = self.instance['fleet_types'][0]['costi']['handling_spoke']

        # --- SOGLIA DI DEVIAZIONE ---
        # Accettiamo percorsi che costano fino al 100% in più (2.0) del migliore.
        # Nota: La letteratura suggerisce 1.2, fino al 20% in più
        self.COST_DEVIATION_CUTOFF = 2.0

        # --- Mappatura Tipi Nodi ---
        # Serve per la funzione _classify_od_type per decidere la strategia di filtraggio
        self.node_types = {}
        for nodo in self.instance.get("nodi", []):
            self.node_types[nodo["id"]] = nodo["tipo"]
            # Es: {'MI': 'HUB', 'PC': 'SPOKE'}


        # --- PRE-PROCESSING DEL GRAFO ---
        # Costruisco una lista di adiacenza per accesso rapido .
        # La struttura è: { "Nodo_Sorgente": [ {arco1}, {arco2}, ... ] }
        self.adj_list = defaultdict(list)
        for edge in self.graph_edges:
            self.adj_list[edge["source"]].append(edge)
        # Pre-calcolo mappa dei nodi per validazioni rapide (opzionale ma utile)


        print(f"[INIT] Grafo inizializzato: {len(self.adj_list)} nodi attivi.")
        print(f"[INIT] Parametri: Max Paths={self.TARGET_PATHS}, Max Stops={self.MAX_INTERMEDIATE_STOPS}, Tolleranza={self.TOLERANCE}h")

    # --- FUNZIONI UTILI ---

    def _get_city_from_node(self, node_id):
        """Estrae il nome della città dall'ID del nodo spazio-temporale.
        Esempio: "Mi_10" -> "Mi"         """
        return node_id.split("_")[0]

    def _extract_topology(self, path_sequence):
        """
        Estrae la sequenza 'pura' delle città visitate, ignorando gli orari.
        Es. [MI_00 -> MI_01 -> BO_06] diventa "MI-BO".
        Serve per raggruppare i percorsi identici ma con orari diversi.
        """
        # Partiamo dalla città di origine del primo arco
        cities = [path_sequence[0]['origin']]
        for arc in path_sequence:
            target_city = arc['destination']
            # Se la destinazione dell'arco è diversa dall'ultima città registrata, è un movimento reale.
            # (Ignoriamo gli archi HOLD che rimangono nella stessa città)
            if target_city != cities[-1]:
                cities.append(target_city)
        return "-".join(cities) # Uniamo con trattino: "MI-BO-TO"

    def _find_valid_start_node(self, origin_city, release_time):
        """Cerca il primo nodo valido nel grafo a partire dal release time.
        Returns:
            start_node_id (str): Es. "PC_08"
            wait_time (int): Ore di attesa prima dell'apertura (storage iniziale)
        """
        # Cerchiamo per un periodo ragionevole (es. 24 ore dall'invio)
        # Se la merce è pronta alle 23 e il nodo apre alle 8 del giorno dopo, dobbiamo trovarlo.
        for offset in range(0, 48):
            absolute_t = release_time + offset

            # Mappiamo il tempo assoluto sul ciclo giornaliero del grafo (0-23)
            graph_hour = absolute_t % 24
            candidate_node = f"{origin_city}_{graph_hour:02d}"
            # Costruisce la stringa ID del nodo ipotetico.
            # La f-string combina la città (origin_city) con il tempo (t).
            # La formattazione ":02d" forza il numero a 2 cifre (es. 0 diventa "00", 8 diventa "08").
            # Risultato esempio: "PC_00", "PC_01", ..., "PC_08".

            if candidate_node in self.adj_list:
                # Controlla se questo ID esiste effettivamente nella lista di adiacenza del grafo.
                # Nel grafo, i nodi esistono SOLO se la struttura è aperta in quell'ora.
                # Se PC apre alle 8, "PC_00" non sarà in adj_list, ma "PC_08" sì.

                return candidate_node, offset
                # Se il nodo esiste, abbiamo trovato il primo orario utile per entrare nella rete.

        return None, 0
        # Se il ciclo finisce senza aver trovato nessun nodo. Significa che non è possibile partire.

    def find_paths_for_commodity(self, commodity, debug_mode= False):
        """
        Esegue la ricerca dei percorsi ottimali per una singola commodity.
        Implementa l'algoritmo di ricerca con Pruning.
        Args:
            commodity (dict): Oggetto commodity dal JSON (origin_node, dest_node, release_time, due_date_time).
        Returns:
            list: Lista dei migliori percorsi trovati (ordinati per costo/tempo).
        """
        k_id = commodity["id"]
        origin_city = commodity["origin_node"]
        dest_city = commodity["dest_node"]
        release_time = int(commodity["release_time"])
        due_time = int(commodity["due_date_time"])

        # Calcolo scadenza massima (Due Date + Tolleranza)
        effective_due_date = due_time + self.TOLERANCE

        # 1. Inizializzazione
        start_node_graph_id, wait_time = self._find_valid_start_node(origin_city, release_time)
        # --- DEBUG MIRATO: PERCHÉ FALLISCE? ---
        if not start_node_graph_id:
            if debug_mode:
                print(
                    f"[ERRORE] Nessun nodo di partenza trovato per {origin_city} tra t={release_time} e t={self.HORIZON}")
                print(f"       Verificare orari di apertura nel file istanza o nel grafo.")
            return []
        # Recuperiamo l'ora di apertura effettiva, è il release_time + l'attesa per l'apertura
        actual_start_time = release_time + wait_time
        if debug_mode:
            print(f"--- DEBUG {k_id} ---")
            print(f"   Richiesta: {origin_city} (Release {release_time}) -> {dest_city}")
            print(f"   Nodo Start effettivo trovato: {start_node_graph_id}. Ha {len(self.adj_list[start_node_graph_id])} archi uscenti.")

        # 2. Ricerca Ampia
        # Cerchiamo fino a tot. Percorsi grezzi per essere sicuri di trovare tutte le opzioni valide
        # prima di applicare il taglio del %.
        RAW_SEARCH_LIMIT = 500

        # Struttura della Coda di Priorità (Heap).
        # Python estrae sempre l'elemento più piccolo. L'ordine degli elementi nella tupla è CRUCIALE:
        # 1. COSTO: Il criterio principale.
        # 2. TEMPO: A parità di costo, preferiamo chi arriva prima.
        # 3. PUSH COUNT: Tie-Breaker. Un numero univoco per rompere le parità ed evitare crash su confronti impossibili.
        # 4. NODO ID: Per identificazione.
        # 5. PATH: La lista degli archi percorsi (non usata per ordinare).
        # 6. VISITED: Il set delle città visitate (non usato per ordinare).


        push_count = 0  # Contatore univoco per spareggio
        priority_queue = []
        # Crea una lista vuota che fungerà da "Coda di Priorità" (Min-Heap).

        # Quando la merce parte, paga subito il primo handling per salire sul camion!
        handling_partenza = self.COST_HAND_HUB if self.node_types.get(origin_city) == "HUB" else self.COST_HAND_SPOKE

        heapq.heappush(priority_queue, (handling_partenza, actual_start_time, push_count, start_node_graph_id, [], {origin_city}))        # Inserisce il punto di partenza nella coda.
        # - handling_partenza: Costo iniziale.
        # - time: Orario di partenza (es. 0 o 8 se apre dopo).
        # - push_count: Contatore univoco
        # - start_node: Il nodo fisico (es. "PC_08").
        # - []: La lista degli archi percorsi è vuota.
        # - {origin_city}: Abbiamo visitato solo la città di origine.
        # Lista vuota che conterrà i percorsi completi (dall'origine alla destinazione) che superano tutti i controlli.
        push_count +=1

        raw_paths = [] # Lista dove accumuleremo i percorsi grezzi trovati
        iter_count = 0
        MAX_ITERATIONS = 200000  # Protezione loop infiniti

        # CICLO PRINCIPALE (ESPLORAZIONE BEST-FIRST)
        while priority_queue:
            # Il ciclo continua finché ci sono percorsi aperti ("strade da esplorare") nella coda.
            iter_count += 1
            if iter_count > MAX_ITERATIONS:
                if debug_mode: print("[WARNING] Raggiunto limite iterazioni! Uscita forzata.")
                break
            # Se abbiamo girato troppo a lungo senza finire, forziamo l'uscita per evitare crash.

            # ESTRAI IL PERCORSO MIGLIORE ATTUALE
            curr_cost, curr_abs_time, _, u_id, path, visited_cities = heapq.heappop(priority_queue)
            # heapq.heappop estrae dalla coda il percorso che ha il 'curr_cost' PIÙ BASSO in assoluto tra tutti quelli aperti.
            # NOTA: Qui 'curr_cost' include gli sconti Hub (se presenti nel JSON 'cost'), quindi la ricerca favorisce gli Hub.

            # Se abbiamo già trovato K percorsi, potremmo fermarci?
            # Escono in ordine di costo. Quindi sì, possiamo fermarci.
            # è inutile continuare perché i successivi costeranno sicuramente di più.
            if len(raw_paths) >= RAW_SEARCH_LIMIT:
                break

            u_city = self._get_city_from_node(u_id)
            # Estrae il nome della città (es. "MI") dal nodo corrente (es. "MI_15").

            # CONTROLLO DESTINAZIONE (GOAL TEST)
            if u_city == dest_city:
                # Visitati: {MI, TO} -> len 2 -> Intermedi 0. Correct.
                # Visitati: {MI, BO, TO} -> len 3 -> Intermedi 1. Correct.
                num_intermediate = max(0, len(visited_cities) - 2)

                # --- FORMATTAZIONE ORARIO UMANO ---
                # Esempio: curr_abs_time = 25 (01:00 del giorno dopo)
                # arrival_h = 25 % 24 = 1
                # days_later = 25 // 24 = 1

                # Calcolo rispetto al release time della commodity per sapere "quanti giorni dopo la partenza"
                days_from_start = curr_abs_time // 24
                hour_of_day = curr_abs_time % 24

                # Salviamo il percorso
                raw_paths.append({
                    "sequence": path,
                    # 1. ARROTONDAMENTO COSTI (2 decimali fissi)
                    "search_cost": round(curr_cost, 2),       # (Opzionale) Costo scontato usato per la ricerca
                    # 2. GESTIONE ORARIO
                    "arrival_time": curr_abs_time,
                    "arrival_h": hour_of_day,                 # Ora dell'orologio (0-23)
                    "days_later": days_from_start,            # +0, +1, +2 giorni dopo l'inizio

                    "num_hubs": num_intermediate,
                    "is_late": curr_abs_time > due_time,  # Flag per indicare se usa la tolleranza
                    # Serve al solver: Se scegli un percorso con is_late=True,
                    # aggiungi una penalità di 1000€ alla funzione obiettivo
                    "topology": self._extract_topology(path) # Salviamo subito la firma topologica (es. "MI-TO")
                })
                continue  # Continua a cercare altri percorsi (Dijkstra K-Shortest)
                # IMPORTANTE: Non facciamo "break" qui. Vogliamo trovare ALTRI percorsi (il 2°, il 3° migliore).
                # "continue" salta l'espansione di questo ramo (perché siamo arrivati) e torna all'inizio del while
                # per estrarre il prossimo percorso promettente dalla coda.

            if u_id not in self.adj_list: continue
            # Se il nodo è un vicolo cieco (non ha archi uscenti nel grafo), abbandoniamo questo ramo.

            # ESPANSIONE
            for arc in self.adj_list[u_id]:
                # Itera su tutti i possibili archi che partono dal nodo 'u' (es. viaggi verso altre città o attese).
                v_id = arc["target"]
                # Identifica il nodo di arrivo dell'arco.

                # Lettura dati arco dal JSON
                # NOTA: Usiamo 'cost' che contiene lo sconto (0.8) per guidare la ricerca
                cost_arc = arc["cost"]
                travel_time = arc["travel_time"]

                # VINCOLO 1: TEMPO
                # --- CALCOLO NUOVO TEMPO ASSOLUTO ---
                # Non guardiamo l'ora del nodo v_id (che è ciclica 0-23).
                # Sommiamo la durata del viaggio al tempo assoluto corrente.
                new_abs_time = curr_abs_time + travel_time
                if new_abs_time > effective_due_date: continue

                # VINCOLO: NO CICLI / NO SPOKE INTERMEDI / MAX HOOP
                v_city = self._get_city_from_node(v_id)    # Città di destinazione dell'arco.
                is_move = (v_city != u_city)

                handling_fee = 0.0  # Di base se aspetta (HOLD) l'handling è zero

                if is_move:
                    # NO CICLI
                    # EVITARE I CICLI: Se sto viaggiando verso "Milano" ma ero già stato a "Milano" in precedenza
                    # in questo percorso, è un giro inutile. Lo scartiamo.
                    if v_city in visited_cities: continue

                    # NO SPOKE TRANSIT
                    # Se arrivo in una città che non è la destinazione finale...
                    if v_city != dest_city:
                        # ...questa città DEVE essere un HUB. Se è uno Spoke, scarta.
                        if self.node_types.get(v_city) == "SPOKE":
                            continue

                    # MAX FERMATE INTERMEDIE
                    count_interm = 0
                    temp_visited = visited_cities.copy()
                    # Creiamo una copia del set delle città visitate per non usare quello del nodo padre.
                    temp_visited.add(v_city)
                    # Se ci siamo mossi in una nuova città, la aggiungiamo al "passaporto" delle città visitate.

                    for c in temp_visited:
                        if c != origin_city and c != dest_city:
                            count_interm += 1
                    # Conta quanti nodi nel set non sono né l'origine né la destinazione finale.

                    if count_interm > self.MAX_INTERMEDIATE_STOPS:
                        continue
                        # PRUNING TOPOLOGICO: Se il percorso sta diventando troppo complesso (troppi consolidamenti), lo scartiamo.

                    new_visited = temp_visited
                    # Siccome mi sto muovendo verso una nuova città (Hub o Spoke),
                    # dico a Dijkstra che il magazziniere costerà
                    if self.node_types.get(v_city) == 'HUB':
                        handling_fee = self.COST_HAND_HUB
                    else:
                        handling_fee = self.COST_HAND_SPOKE
                else:
                    new_visited = visited_cities.copy()  # HOLD (stessa città)
                    # Creiamo una copia del set delle città visitate per non usare quello del nodo padre.

                # AGGIUNTA ALLA CODA (Ordinata automaticamente per costo totale crescente)
                heapq.heappush(priority_queue, (
                    curr_cost + cost_arc +handling_fee,       # Nuovo costo totale accumulato
                    new_abs_time,               # Nuovo tempo
                    push_count,                 # TIE-BREAKER UNIVOCO
                    v_id,                       # Nuovo nodo corrente
                    path + [arc],               # Lista degli archi aggiornata (Path History)
                    new_visited                 # Set delle città visitate aggiornato
                ))
                push_count += 1                 # Incrementiamo sempre

        # --- SMART FILTERING ---
        # Qui applichiamo le logiche di O'Kelly (Deviation, Topology Classification)
        # per scegliere i 20 percorsi "campioni" tra i 1000 grezzi trovati.

        # Controllo di sicurezza: Se la lista 'raw_paths' è vuota (nessun percorso trovato)
        if not raw_paths: return []

        # A. PULIZIA DEI COSTI (Rimozione Penalità Euristiche)
        # Durante Dijkstra, avevamo aggiunto +20.0€ finti agli archi HOLD per scoraggiare le attese.
        # Ora dobbiamo ricalcolare il costo VERO (quello che paga l'azienda) per fare confronti onesti.

        # Iteriamo su ogni percorso 'p' nella lista dei percorsi grezzi.
        for p in raw_paths:
            # Costo di trazione (Benzina/Autista)
            costo_benzina = 0.0
            # Costo di stazionamento (Holding temporale)
            costo_attesa = 0.0

            # 1. Somma dei costi puri degli archi
            for a in p['sequence']:
                if a['type'] == 'MOVE':
                    costo_benzina += a.get('true_cost', a['cost'])  # Uso il true_cost senza sconto
                else:
                    costo_attesa += a['cost']  # Costo orario del magazzino

            # 2. Ricalcolo dell'handling sulle città effettivamente toccate (evita doppi pagamenti in caso di HOLD)
            citta_visitate_reali = [origin_city]
            for a in p['sequence']:
                if a['type'] == 'MOVE':
                    citta_visitate_reali.append(a['destination'])

            costo_handling = 0.0
            for city in citta_visitate_reali:
                if self.node_types.get(city) == 'HUB':
                    costo_handling += self.COST_HAND_HUB
                else:
                    costo_handling += self.COST_HAND_SPOKE
            # 3. ASSEGNAZIONE PARAMETRI AL DIZIONARIO DEL PERCORSO
            # Parametro h_p: Costo marginale unitario associato alla variabile x_p^k.
            # handling e sosta
            p['hp'] = round(costo_handling+ costo_attesa, 2)
            # Parametro ausiliario per la valutazione euristica
            p['total_cost'] = round(costo_benzina + costo_attesa + costo_handling, 2)

        # B. TROVARE IL "BEST PATH" (La Baseline)
        # Per applicare il filtro di deviazione (Cutoff), dobbiamo sapere qual è il prezzo minimo possibile.

        # Ordiniamo la lista 'raw_paths' in base al costo totale (dal più economico al più costoso).
        raw_paths.sort(key=lambda x: x['total_cost'])
        # Il primo elemento della lista ordinata (indice 0) è sicuramente il migliore in assoluto.
        # Salviamo il suo costo in una variabile di riferimento.
        best_path_cost = raw_paths[0]['total_cost']

        # C. FILTRO "DEVIATION" (Soglia Rigida O'Kelly)
        # Scartiamo i percorsi che costano troppo rispetto al migliore.
        # Se il migliore costa 100€ e il cutoff è 1.20 (20%), accettiamo fino a 120€.

        # Calcoliamo il costo massimo ammissibile moltiplicando il costo migliore per il fattore di cutoff.
        max_allowed_cost = best_path_cost * self.COST_DEVIATION_CUTOFF

        # Creiamo una nuova lista 'valid_paths' usando una List Comprehension (filtro rapido).
        # Inseriamo solo i percorsi 'p' il cui costo è minore o uguale al massimo consentito.
        valid_paths = [p for p in raw_paths if p['total_cost'] <= max_allowed_cost]
        # Se siamo in modalità debug, stampiamo quanti percorsi sono sopravvissuti al taglio.
        if debug_mode:
            print(f"   Percorsi grezzi: {len(raw_paths)}. Validi (Cutoff {max_allowed_cost:.2f}€): {len(valid_paths)}")

        # D. RAGGRUPPAMENTO PER TOPOLOGIA (Classificazione)
        # Vogliamo raggruppare i percorsi che fanno la stessa strada fisica (es. MI-BO-TO)
        # ma a orari diversi.

        # Creiamo un dizionario di liste (defaultdict).
        # Chiave: Stringa della topologia (es. "MI-TO"). Valore: Lista di percorsi con quella topologia.
        paths_by_topo = defaultdict(list)

        # Iteriamo su tutti i percorsi sopravvissuti al filtro.
        for p in valid_paths:
            # Aggiungiamo il percorso alla lista corrispondente alla sua chiave topologica.
            paths_by_topo[p['topology']].append(p)

        # E. SELEZIONE STRATEGICA (Riempimento del Basket finale)
        # Dobbiamo scegliere i 20 percorsi finali (TARGET_PATHS).
        # La strategia è: Favorire la topologia migliore (più economica), poi diversificare.

        # Ordiniamo le CHIAVI delle topologie (le stringhe "MI-TO", "MI-BO-TO"...)
        # in base al costo del loro percorso rappresentante più economico.
        # Così 'sorted_topos[0]' sarà la topologia vincente (es. la via diretta).
        sorted_topos = sorted(paths_by_topo.keys(), key=lambda t: paths_by_topo[t][0]['total_cost'])

        # Inizializziamo la lista vuota che conterrà i risultati finali.
        final_selection = []

        # --- STRATEGIA: "Fill with Best Topology, then Diversify" ---

        # PASSO 1: Assicuriamo una solida copertura oraria sulla rotta principale.
        # Non vogliamo prendere solo 1 orario della via diretta e poi 19 giri strani.
        # Vogliamo coprire bene la via diretta perché è la più efficiente.

        # Identifichiamo la topologia migliore (la prima della lista ordinata).
        best_topo = sorted_topos[0]

        # Recuperiamo tutti i percorsi disponibili per questa topologia migliore.
        primary_options = paths_by_topo[best_topo]

        # Decidiamo quanti slot riservare alla topologia principale.
        # Usiamo il 60% del target (es. 12 su 20).
        limit_primary = int(self.TARGET_PATHS * 0.6)

        # Aggiungiamo alla selezione finale i primi N percorsi della topologia principale.
        # 'extend' aggiunge elementi di una lista a un'altra lista.
        final_selection.extend(primary_options[:limit_primary])

        # PASSO 2: Riempiamo gli slot rimanenti (es. gli ultimi 8) con le alternative.
        # Cicliano tra TUTTE le topologie valide (inclusa la primaria se ha altri orari)
        # per garantire varietà se ci sono alternative, o profondità se non ce ne sono.

        # Copiamo la lista delle topologie ordinate in una variabile di comodo 'pool_topos'.
        pool_topos = sorted_topos

        # Iniziamo un ciclo while che continua finché non abbiamo riempito tutti i 20 slot.
        while len(final_selection) < self.TARGET_PATHS:
            # Flag per sapere se in questo "giro" abbiamo trovato qualcosa da aggiungere.
            added = False
            # Iteriamo su ogni topologia disponibile nel pool (dalla migliore alla peggiore).
            for topo in pool_topos:

                # Recuperiamo le opzioni (percorsi) per questa specifica topologia.
                options = paths_by_topo[topo]

                # Cerchiamo dentro le opzioni un percorso che NON abbiamo ancora preso.
                for opt in options:
                    # Se questo percorso 'opt' non è già nella lista finale...
                    if opt not in final_selection:
                        # ...lo aggiungiamo!
                        final_selection.append(opt)
                        # Segnaliamo che abbiamo aggiunto qualcosa.
                        added = True
                        # 'break' interrompe il ciclo interno (sulle opzioni).
                        # Perché? Per passare subito alla PROSSIMA topologia.
                        # Questo garantisce la varietà: prendiamo 1 dalla topo A, 1 dalla topo B, 1 dalla C...
                        break

                        # Controlliamo se abbiamo raggiunto il target (20 percorsi).
                # Se sì, usciamo subito dal ciclo for delle topologie.
                if len(final_selection) >= self.TARGET_PATHS: break

            # Se abbiamo finito il giro di tutte le topologie e non abbiamo aggiunto nulla (added = False)...
            # ...significa che abbiamo esaurito TUTTI i percorsi validi disponibili.
            if not added:
                # Interrompiamo il while per evitare un loop infinito.
                break

        # F. ORDINAMENTO FINALE
        # Prima di restituire il risultato, diamo una riordinata finale per pulizia.
        # I percorsi nel file JSON appariranno dal meno costoso al più costoso.
        final_selection.sort(key=lambda x: x['total_cost'])

        # Restituiamo la lista finale al chiamante.
        return final_selection

def carica_dati_e_verifiche():
    """
    Funzione ausiliaria per caricare i JSON ed effettuare validazioni preliminari.
    """
    print("--- FASE 1: CARICAMENTO E VERIFICA DATI ---")
    # Verifica esistenza file
    if not os.path.exists(FILE_ISTANZA):
        raise FileNotFoundError(f"ERRORE CRITICO: File '{FILE_ISTANZA}' non trovato.")
    if not os.path.exists(FILE_GRAFO):
        raise FileNotFoundError(f"ERRORE CRITICO: File '{FILE_GRAFO}' non trovato.")
    # Parsing JSON
    try:
        with open(FILE_ISTANZA, 'r') as f:
            instance = json.load(f)

        with open(FILE_GRAFO, 'r') as f:
            graph = json.load(f)

    except json.JSONDecodeError as e:
        raise ValueError(f"ERRORE FORMATO JSON: {e}")

    # Controllo presenza parametri vitali

    required = ["max_hubs_visitabili", "num_percorsi_da_generare", "tolleranza_ritardo_h"]
    params = instance.get("parametri_globali", {})
    missing = [p for p in required if p not in params]

    if missing:
        print(f"[WARNING] Parametri mancanti nel JSON: {missing}. Verranno usati valori di default.")

    else:
        print("[OK] Tutti i parametri di configurazione trovati.")

    return instance, graph

def main():
    """
    Entry point principale dello script.
    """
    print("-" * 70)
    print("  GENERATORE DI PERCORSI CANDIDATI (PFLP-TS)")
    print("-" * 70 + "\n")

    try:
        # 1. Caricamento Dati
        instance, graph = carica_dati_e_verifiche()
        # 2. Inizializzazione Engine
        generator = PathGenerator(instance, graph)
        commodities = instance.get("commodities", [])

        # Inizializza strutture risultati.
        all_results = {}
        total_paths_found = 0
        commodities_with_zero_paths = 0

        print(f"\n--- FASE 2: ELABORAZIONE {len(commodities)} COMMODITIES ---")
        start_time_total = time.time()
        # 3. Iterazione su tutte le commodities
        for i, k in enumerate(commodities):
            k_id = k["id"]
            # Feedback visivo progresso
            # Debug sulla prima e sulle commodity problematiche
            do_debug = (i == 0)

            # Stampa progresso ogni 10 iterazioni.
            if i % 10 == 0:
                sys.stdout.write(f"\rProcessing: {i}/{len(commodities)} completati...")
                sys.stdout.flush()

            # --- CHIAMATA AL GENERATORE ---
            paths = generator.find_paths_for_commodity(k, debug_mode=do_debug)

            # --- DEBUGGING E STAMPA ---

            # --- LOGICA DI RETRY DEBUG ---
            # Se non troviamo percorsi per una commodity, rilanciamo con debug attivo
            # per stampare a video il motivo (es. "Nodo non trovato").
            if not paths and not do_debug and commodities_with_zero_paths < 3:
                print(f"\n[INFO] Attivo debug per commodity fallita: {k_id}")
                generator.find_paths_for_commodity(k, debug_mode=True)
                commodities_with_zero_paths += 1
                # Incrementa contatore fallimenti.
            elif not paths:
                # Incrementa contatore fallimenti (senza ristampare debug).
                commodities_with_zero_paths += 1

            is_debug_target = (i % 10 == 0) or (len(paths) == 0)

            if is_debug_target:
                print(f"\n\n{'=' * 60}")
                print(f" [DEBUG] ANALISI COMMODITY {k_id}")
                print(f"{'-' * 60}")
                print(f"  Origine:  {k['origin_node']:<5} | Release: t={k['release_time']}")
                print(
                    f"  Destinaz: {k['dest_node']:<5} | Due:     t={k['due_date_time']} (+{generator.TOLERANCE}h toll.)")
                print(f"  Status:   {'OK' if paths else 'FALLITO'}")
                print(f"  Percorsi Generati: {len(paths)} / {generator.TARGET_PATHS}")

                if not paths:
                    print(f"\n  [!!!] ATTENZIONE: Nessun percorso trovato!")
                    print(f"Possibili cause: Orizzonte temporale corto, grafo disconnesso, vincoli stretti.")
                    commodities_with_zero_paths += 1
                else:
                    # --- STATISTICHE SUI PERCORSI TROVATI ---
                    # Contiamo quante topologie diverse abbiamo trovato (es. MI-TO vs MI-BO-TO)
                    topologie_uniche = set(p['topology'] for p in paths)
                    print(f"Varietà Topologica: {len(topologie_uniche)} strade diverse trovate.")

                    # STAMPA IL MIGLIORE (BEST)
                    best = paths[0]
                    print(f"\n BEST PATH (Rank 1)")
                    print(f"• Topologia: {best['topology']}")
                    print(f"• Costo:     {best['total_cost']:.2f} €")
                    print(
                        f"• Orari:     Partenza t={best['sequence'][0]['source'].split('_')[1]} -> Arrivo t={best['arrival_time']}")
                    print(f"• Ritardo:   {'SI' if best['is_late'] else 'NO'}")

                    # STAMPA UNA ALTERNATIVA (se esiste e ha topologia diversa)
                    # Cerchiamo il primo percorso che fa una strada diversa dal primo
                    alt_path = next((p for p in paths if p['topology'] != best['topology']), None)

                    if alt_path:
                        print(f"\n ALTERNATIVA GEOGRAFICA")
                        print(f"Topologia: {alt_path['topology']}")
                        print(
                            f"Costo:     {alt_path['total_cost']:.2f} € (Diff: +{alt_path['total_cost'] - best['total_cost']:.2f} €)")
                    elif len(paths) > 1:
                        # Se non ci sono strade diverse, stampiamo l'ultimo per vedere la differenza di orario/costo
                        worst = paths[-1]
                        print(f"\n ALTERNATIVA TEMPORALE (Rank {len(paths)})")
                        print(f"Costo:     {worst['total_cost']:.2f} €")
                        print(f"Arrivo:    t={worst['arrival_time']}")
                print(f"{'=' * 60}\n")
            # Salvataggio in memoria
            all_results[k_id] = paths
            total_paths_found += len(paths)

        elapsed = time.time() - start_time_total

        # Salvataggio

        # 1. Calcoliamo le statistiche PRIMA di salvare per poterle mettere nel JSON
        total_late_paths = sum(1 for percorsi in all_results.values() for p in percorsi if p['is_late'])
        comm_servite = len(commodities) - commodities_with_zero_paths
        media_perc = (total_paths_found / len(commodities)) if len(commodities) > 0 else 0.0

        # Creiamo un dizionario con le statistiche
        stats = {
            "tempo_elaborazione_sec": round(elapsed, 2),
            "commodities_totali": len(commodities),
            "commodities_servite": comm_servite,
            "commodities_non_servite": commodities_with_zero_paths,
            "totale_percorsi_generati": total_paths_found,
            "percorsi_in_ritardo": total_late_paths,
            "media_percorsi_per_comm": round(media_perc, 1)
        }

        # Creiamo il contenitore finale per il JSON
        output_finale = {
            "statistiche": stats,
            "risultati_commodities": all_results
        }

        print(f"\nScrittura risultati su '{FILE_OUTPUT}' in corso...")

        # Scrittura fisica su disco
        with open(FILE_OUTPUT, 'w') as f:
            json.dump(output_finale, f, indent=4)
            f.flush()  # Assicura che il buffer sia svuotato
            os.fsync(f.fileno())  # Forza la scrittura su disco

        # Verifica esistenza
        if os.path.exists(FILE_OUTPUT):
            print(f"FILE SALVATO CORRETTAMENTE!")
        else:
            print(f"ERRORE: Il file non risulta salvato!")

        print("\n" + "-" * 60)
        print(f"  REPORT ESECUZIONE PATH GENERATOR")
        print("-" * 60)
        print(f"Tempo elaborazione:  {elapsed:.2f} secondi")
        print(f"Commodities totali:  {len(commodities)}")
        print(f"- Servite:           {len(commodities) - commodities_with_zero_paths}")
        print(
            f"- Non Servite:       {commodities_with_zero_paths} {'(CRITICO!)' if commodities_with_zero_paths > 0 else 'ok'}")
        print("-" * 60)
        print(f"Statistiche Percorsi:")
        print(f"- Totale Generati:   {total_paths_found}")
        print(f"- Percorsi in Ritardo: {total_late_paths} (accettati con tolleranza)")
        if len(commodities) > 0:
            print(f"- Media percorsi/comm: {total_paths_found / len(commodities):.1f}")
        print("-" * 60)
        print(f"  File salvato: {os.path.abspath(FILE_OUTPUT)}")


    except Exception as e:
        # Gestione errori globale: stampa lo stack trace se qualcosa esplode.
        print(f"\n\n[FATAL ERROR] Si è verificato un errore imprevisto:")
        print(f"{e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()