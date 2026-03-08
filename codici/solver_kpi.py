# ---------------------------------------------------------------------------
# NOME FILE: solver_kpi.py
# AUTORE: Angelica Budetti
# DATA: Febbraio 2026
#
# DESCRIZIONE:
# Modello Matematico di Ottimizzazione (Fase 3 - Service Network Design).
# Questo script prende in input i percorsi candidati generati precedentemente
# e utilizza il solutore Gurobi per decidere quali servizi camion (Linehaul)
# attivare e quali percorsi far fare alle merci, minimizzando il costo totale.
#
# OBIETTIVO:
# Risolvere il problema "Path-Based Formulation" (PFLP-TS).
# Trova il bilanciamento perfetto tra il costo fisso di far viaggiare i camion
# (variabili Tau) e il costo variabile di handling/sosta delle merci nei
# magazzini (variabili X), rispettando la capacità massima dei veicoli.
#
# OUTPUT:
# Un file JSON contenente i KPI logistici avanzati (Load Factor, Cost Savings,
# Circuity) e il piano dettagliato di instradamento pronto per la Fase 4.
# ---------------------------------------------------------------------------
import json
import math
import gurobipy as gp
from gurobipy import GRB

def calcola_km_diretti(lat1, lon1, lat2, lon2):
    """Calcola la distanza ortodromica (in km) tra due punti GPS
        utilizzando la formula dell'Emisenoverso.
        Successivamente calcola la distanza reale
        utilizzando l'indice di tortuosità"""
    TORTUOSITA = 1.29  # Fattore correttivo strada/aria (es. 1.29 è standard letteratura)
    R = 6371.0 # Raggio della Terra
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2)**2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    km_linea_d_aria = R * c
    return km_linea_d_aria * TORTUOSITA

# --- IMPOSTAZIONI NOMI FILE ---
# MODIFICARE SOLO IL NUMERO DEL CASO QUI (es. 32, 48, 80...)
CASO_ID = ("32")

NOME_FILE_ISTANZA = f"istanza_NordItalia_CASO{CASO_ID}.json"

NOME_FILE_SERVIZI = "servizi_NordItalia.json"  # Questo è unico per tutti

NOME_FILE_PERCORSI = f"percorsi_candidati_CASO{CASO_ID}.json"

NOME_FILE_OUTPUT = f"risoluzione_CASO{CASO_ID}_A.json"

# ==============================================================================
# FASE 1: LETTURA DEI DATI E PREPARAZIONE
# ==============================================================================
print("--- FASE 1: LEGGERE I FILE ---")

try:
    with open(NOME_FILE_ISTANZA, 'r') as f:
        istanza = json.load(f)

    with open(NOME_FILE_SERVIZI, 'r') as f:
        services_list = json.load(f)

    with open(NOME_FILE_PERCORSI, 'r') as f:
        # Legge il file misto (Statistiche + Risultati) generato dal Path Generator
        dati_percorsi = json.load(f)
        if "risultati_commodities" in dati_percorsi:
            paths_dict = dati_percorsi["risultati_commodities"]
        else:
            paths_dict = dati_percorsi
except FileNotFoundError as e:
    print(f"[ERRORE FATALE] File non trovato: {e.filename}. Controlla i nomi!")
    exit(1)


# Estraggo la capacità fisica del camion (es. 33 pallet)
CAPACITA_CAMION = istanza['fleet_types'][0]['capacita_qty']
print(f"Dati caricati! Commodities: {len(paths_dict)} | Servizi: {len(services_list)} | Capacità: {CAPACITA_CAMION}")

# --- CREAZIONE DIZIONARI DI APPOGGIO (Per velocizzare Gurobi e l'analisi) ---

# Questo dizionario mi serve dopo per sapere, ad esempio, quanto costa un servizio specifico.
servizi_db = {s['id']: s for s in services_list}

# Questo è cruciale: mi permette di sapere quale "Servizio ID" corrisponde a una mossa da A a B.
map_arco_to_serviceID = {(s['graph_arc_source'], s['graph_arc_target']): s['id'] for s in services_list}

# Mi salvo a parte il volume (qty) di ogni merce per calcolare velocemente il Load Factor dopo.
comm_info = {c['id']: {'qty': c['quantity']} for c in istanza['commodities']}

# ==============================================================================
# FASE 2: COSTRUZIONE DEL MODELLO GUROBI (Modello A - Design Balanced)
# ==============================================================================
print("\n--- FASE 2: COSTRUIRE IL MODELLO ---")
model = gp.Model("PFLP_Model_A_KPI")

# --- DEFINIZIONE VARIABILI ---
# TAU (τ): Quanti camion attivo per ogni servizio? (Intero)
tau = {}
for s in services_list:
    tau[s['id']] = model.addVar(vtype=GRB.INTEGER, obj=s['cost_activation'], name=f"tau_{s['id']}")

# X (x): Prendo o no questo percorso per questa merce? (Binario)
x = {}
for k_id, lista_percorsi in paths_dict.items():
    # 1. Recupero q_k (Quantità di pallet della merce K)
    qty_k = comm_info[k_id]['qty']

    for p_index, percorso in enumerate(lista_percorsi):
        # 2. Recupero il Costo Marginale Unitario (h_p) GIA' calcolato nel Path Generator
        # hp contiene solo i costi di handling e i costi di stoccaggio orario
        h_p = percorso['hp']

        # 3. APPLICO LA FORMULA LATEX: h_p * q_k
        costo_variabile_merce = h_p * qty_k

        # 4. Aggiungo penalità se Gurobi sceglie una strada in ritardo
        if percorso.get('is_late', False):
            # Assumiamo una penalità di 1000€ (o leggila dai parametri se l'hai messa nel JSON)
            penalita = istanza.get('parametri_globali', {}).get('penalita_ritardo_unitario', 1000)
            costo_variabile_merce += penalita

        # 5. Creo la variabile in Gurobi con il VERO costo marginale depurato
        x[k_id, p_index] = model.addVar(
            vtype=GRB.BINARY,
            obj=costo_variabile_merce,    # non c'è il doppio pagamento
            name=f"x_{k_id}_{p_index}"
        )

# Comunico a Gurobi che ho creato le variabili
model.update()

# --- DEFINIZIONE VINCOLI ---
# Vincolo 1: Single Path (La merce non si divide, sceglie 1 solo percorso)
for k_id, lista_percorsi in paths_dict.items():
    model.addConstr(gp.quicksum(x[k_id, i] for i in range(len(lista_percorsi))) == 1, name=f"Cover_{k_id}")

# Vincolo 2: Capacità (Non superare i 33 pallet per camion)
utilizzo_servizio = {s['id']: [] for s in services_list}
for k_id, lista_percorsi in paths_dict.items():
    qty_k = comm_info[k_id]['qty']  # Prendo il volume della merce K
    for p_index, percorso in enumerate(lista_percorsi):
        # Guardo tutti gli archi fisici ('MOVE') in questo percorso
        for arco in percorso['sequence']:
            chiave = (arco['source'], arco['target'])
            # Se l'arco corrisponde a un servizio camion...
            if chiave in map_arco_to_serviceID:
                s_id = map_arco_to_serviceID[chiave]
                # ...aggiungo il volume della merce al "peso" totale di quel servizio
                utilizzo_servizio[s_id].append(qty_k * x[k_id, p_index])

# Impongo che la somma dei "pesi" sia minore della Capacità * Numero di Camion
for s_id, lista_carichi in utilizzo_servizio.items():
    model.addConstr(gp.quicksum(lista_carichi) <= CAPACITA_CAMION * tau[s_id], name=f"Cap_{s_id}")

# (Nota: Il Vincolo 3 del Bilanciamento Veicoli è disattivato di proposito per questo Scenario)

# ==============================================================================
# FASE 3: RISOLUZIONE
# ==============================================================================
print("\n--- FASE 3: RISOLVERE ---")
model.ModelSense = GRB.MINIMIZE  # Vogliamo il costo minimo

# --- I "FRENI" AUTOMATICI---

# Freno 1: Se arrivi a un Gap del 2.2% (0.022), fermati.
# inserisco nel caso 160 merci in poi perchè risulta lento.
model.Params.MIPGap = 0.022

# Freno 2: Nnon pensarci per più di 10 minuti (600 secondi) o altro
#model.Params.TimeLimit = 1200

print("Ottimizzazione in corso... Si fermerà da solo raggiunto il Time Limit!") #il Gap o
model.optimize()

# ==============================================================================
# FASE 4: ANALISI E CALCOLO KPI LOGISTICI
# ==============================================================================
if model.status == GRB.OPTIMAL or model.SolCount > 0:
    print("\n" + "=" * 60)
    print("REPORT KPI LOGISTICI (Rif. Erera 2013, Bakir 2021)")
    print("=" * 60)

    # --- PREPARAZIONE DATI POST-OTTIMIZZAZIONE ---
    # Mi salvo il costo finale calcolato da Gurobi
    costo_totale = model.ObjVal

    # Creo una lista solo con gli ID dei camion effettivamente usati (dove tau è > 0.5)
    camion_attivati = [s_id for s_id, v in tau.items() if v.X > 0.5]

    # Calcolo il numero *totale* di veicoli in strada (sommo i valori di tau)
    totale_viaggi_camion = sum(round(tau[s].X) for s in camion_attivati)

    # Raccolgo tutti i dettagli dei percorsi scelti da Gurobi (dove X è 1)
    percorsi_scelti = []
    for (k_id, p_index), var_x in x.items():
        if var_x.X > 0.5:
            # Mi prendo l'oggetto 'percorso' dal JSON originale
            p_data = paths_dict[k_id][p_index].copy()
            p_data['k_id'] = k_id  # Ci aggiungo l'ID merce per comodità
            p_data['qty'] = comm_info[k_id]['qty']  # Ci aggiungo i pallet
            percorsi_scelti.append(p_data)
    if not percorsi_scelti:
        print("Errore: Nessun percorso selezionato. Impossibile calcolare i KPI.")
        exit(1)
    # ---------------------------------------------------------
    # KPI 1: COST BREAKDOWN (Spacchiamo i costi)
    # ---------------------------------------------------------
    # Costo Fisso = Somma dei costi di attivazione per ogni tau acceso
    costo_linehaul = sum(servizi_db[s_id]['cost_activation'] * round(tau[s_id].X) for s_id in camion_attivati)

    # Depuriamo l'obiettivo Gurobi dalle penalità di ritardo
    penalita_totali_applicate = sum(
        istanza.get('parametri_globali', {}).get('penalita_ritardo_unitario', 1000)
        for p in percorsi_scelti if p.get('is_late', False)
    )

    # Costo Variabile = Quello che rimane del costo totale togliendo il fisso
    costo_operativo_reale = costo_totale - penalita_totali_applicate
    costo_routing_handling = costo_operativo_reale - costo_linehaul

    print("\n1. COST BREAKDOWN")
    print(f" - Costo Totale Ottimizzato : {costo_operativo_reale:.2f} €")
    print(f" - Costi Fissi Camion (Linehaul) : {costo_linehaul:.2f} € ({(costo_linehaul / costo_totale) * 100:.1f}%)")
    print(
        f" - Costi Variabili & Handling : {costo_routing_handling:.2f} € ({(costo_routing_handling / costo_totale) * 100:.1f}%)")

    # ---------------------------------------------------------
    # KPI 2: COST SAVINGS (Quanto abbiamo risparmiato?)
    # ---------------------------------------------------------
    # Simulo uno scenario pessimo (Baseline): ogni merce viaggia su un camion dedicato, diretto.
    costo_baseline = 0

    # Dizionario rapido per trovare lat e lon di ogni città
    mappa_nodi = {n['id']: n for n in istanza['nodi']}
    COSTO_KM = istanza['fleet_types'][0]['costi']['variabile_km']
    COSTO_FISSO_CAMION = istanza['fleet_types'][0]['costi']['fisso_attivazione']
    # Costo fisso dei magazzinieri (si paga sempre, anche nel viaggio diretto)
    COST_HAND_HUB = istanza['fleet_types'][0]['costi']['handling_hub']
    COST_HAND_SPOKE = istanza['fleet_types'][0]['costi']['handling_spoke']

    for p in percorsi_scelti:
        qty_k_corrente = p['qty']
        origine_id = p['sequence'][0]['origin']
        destinazione_id = p['sequence'][-1]['destination']

        # 1. Calcolo Distanza Diretta (Spoke-Spoke, Hub-Spoke, ecc. non importa, va dritto!)
        nodo_O = mappa_nodi[origine_id]
        nodo_D = mappa_nodi[destinazione_id]

        km_diretti = calcola_km_diretti(nodo_O['lat'], nodo_O['lon'], nodo_D['lat'], nodo_D['lon'])

        # 2. Costo del Camion Dedicato (Attivazione + Benzina)
        costo_truck_dedicato = COSTO_FISSO_CAMION + (km_diretti * COSTO_KM)

        # 3. Costo Magazzinieri (Si carica a Origine, si scarica a Destinazione, NESSUN Hub intermedio)
        costo_handling_origine = COST_HAND_HUB if nodo_O['tipo'] == 'HUB' else COST_HAND_SPOKE
        costo_handling_dest = COST_HAND_HUB if nodo_D['tipo'] == 'HUB' else COST_HAND_SPOKE

        costo_handling_totale_merce = (costo_handling_origine + costo_handling_dest) * qty_k_corrente

        # Aggiungo al totale del caso peggiore
        costo_baseline += (costo_truck_dedicato + costo_handling_totale_merce)

    # Calcolo la differenza percentuale
    risparmio_perc = ((costo_baseline - costo_operativo_reale) / costo_baseline) * 100 if costo_baseline > 0 else 0

    print("\n2. COST SAVINGS (\u0394 Cost)")
    print(f" - Costo Baseline Stimato (Point-to-Point Dedicato) : {costo_baseline:.2f} €")
    print(f" - Risparmio Generato dall'Algoritmo SND          : {risparmio_perc:.1f}%")


    # ---------------------------------------------------------
    # KPI 3: TRAILER UTILIZATION (Load Factor / Saturazione)
    # ---------------------------------------------------------
    # Per ogni camion acceso, conto quanti pallet ci sono saliti sopra
    pallet_totali_mossi = 0
    for s_id in camion_attivati:
        # Guardo se l'arco del camion è presente in qualcuno dei percorsi scelti
        merci_su_camion = sum(p['qty'] for p in percorsi_scelti if any(
            (arco['source'], arco['target']) == (servizi_db[s_id]['graph_arc_source'],
                                                 servizi_db[s_id]['graph_arc_target']) for arco in p['sequence']))
        pallet_totali_mossi += merci_su_camion

    # Calcolo lo spazio totale messo a disposizione
    capacita_totale_guidata = totale_viaggi_camion * CAPACITA_CAMION
    # Protezione anti-crash: se nessun camion viaggia, la saturazione è zero
    if capacita_totale_guidata > 0:
        load_factor = (pallet_totali_mossi / capacita_totale_guidata) * 100
    else:
        load_factor = 0.0


    print("\n3. TRAILER UTILIZATION")
    print(f" - Veicoli Fisici Attivati (\u03C4) : {totale_viaggi_camion}")
    print(f" - Load Factor Medio Rete : {load_factor:.1f}%")

    # ---------------------------------------------------------
    # KPI 4: CONSOLIDATION RATIO (Tasso di Consolidamento)
    # ---------------------------------------------------------
    # Contiamo quanti "imbarchi" totali sono stati fatti dalle merci.
    # Ogni volta che una merce sale su un camion (arco MOVE), è un imbarco.
    totale_movimenti_merci = sum(1 for p in percorsi_scelti for arco in p['sequence'] if arco['type'] == 'MOVE')

    # Protezione anti-crash: divisione sicura
    if totale_viaggi_camion > 0:
        consolidation_ratio = totale_movimenti_merci / totale_viaggi_camion
    else:
        consolidation_ratio = 0.0

    print("\n4. CONSOLIDATION RATIO")
    print(f" - Spedizioni per Camion (Media) : {consolidation_ratio:.2f} (Target > 1.0)")

    # ---------------------------------------------------------
    # KPI 5: CIRCUITY FACTOR (Deviazione / Allungamento)
    # ---------------------------------------------------------
    circuity_list = []
    for p in percorsi_scelti:
        # Sommo i km reali percorsi dal pacco (solo gli archi MOVE)
        km_percorso = sum(arco.get('km', 0) for arco in p['sequence'] if arco['type'] == 'MOVE')
        origine_id = p['sequence'][0]['origin']
        destinazione_id = p['sequence'][-1]['destination']
        # Correzione divisione per zero
        if origine_id != destinazione_id:
            nodo_O = mappa_nodi[origine_id]
            nodo_D = mappa_nodi[destinazione_id]
            km_diretto_reale = calcola_km_diretti(nodo_O['lat'], nodo_O['lon'], nodo_D['lat'], nodo_D['lon'])

            if km_diretto_reale > 0:
                circuity_list.append(km_percorso / km_diretto_reale)
            else:
                circuity_list.append(1.0)
        else:
            circuity_list.append(1.0)
    avg_circuity = sum(circuity_list) / len(circuity_list) if circuity_list else 1.0
    print("\n5. CIRCUITY FACTOR")
    print(f" - Moltiplicatore Distanza Media : {avg_circuity:.2f}x (Ideale: tra 1.0 e 1.4)")

    # ---------------------------------------------------------
    # KPI 6: HANDLING RATE (Tasso di Trasbordo)
    # ---------------------------------------------------------
    # Guardo la proprietà 'num_hubs' del JSON per ogni percorso
    hubs_visitati = [p.get('num_hubs', 0) for p in percorsi_scelti]

    avg_hubs = sum(hubs_visitati) / len(hubs_visitati)
    zero_stop = hubs_visitati.count(0) / len(hubs_visitati) * 100
    one_stop = hubs_visitati.count(1) / len(hubs_visitati) * 100
    two_stop = hubs_visitati.count(2) / len(hubs_visitati) * 100

    print("\n6. HANDLING RATE (Trasbordi in Magazzino)")
    print(f" - Media Scali per Spedizione : {avg_hubs:.2f} Hubs")
    print(f" - Topologia : {zero_stop:.0f}% Diretti | {one_stop:.0f}% 1-Stop | {two_stop:.0f}% 2-Stop")

    # ---------------------------------------------------------
    # KPI 7: EMPTY REPOSITIONING (Viaggi a Vuoto)
    # ---------------------------------------------------------
    print("\n7. EMPTY REPOSITIONING")
    print(f" - Tasso di Viaggi a Vuoto : 0.0% ")
    print(f"   *NOTA TESI: Modello (Design-Balanced) senza vincoli di flow-conservation.")
    print(f"   Verrà calcolato a posteriori nella Fase 4 (Vehicle Routing).*")

    # ---------------------------------------------------------
    # KPI 8: SERVICE STANDARD & COMPUTATIONAL PERFORMANCE
    # ---------------------------------------------------------
    # Guardo la proprietà 'is_late' generata dal tuo script
    late_deliveries = sum(1 for p in percorsi_scelti if p.get('is_late', False))

    print("\n8. SERVICE STANDARD & SOLVER PERFORMANCE")
    print(f" - Ritardi sulle Due Date : {late_deliveries} spedizioni")
    print(f" - Tempo Risoluzione Gurobi : {model.Runtime:.3f} secondi")
    print(f" - Optimality Gap : {model.MIPGap * 100:.4f}%")
    print("=" * 60 + "\n")

    # ==============================================================================
    # 5. ESPORTAZIONE OUTPUT IN JSON (Per la Fase 4 - Vehicle Routing)
    # ==============================================================================
    # Stampo a schermo un avviso per far capire all'utente a che punto siamo
    print("\n SALVATAGGIO OUTPUT IN CORSO...")

    # Creo un grande dizionario (struttura dati) che conterrà tutto l'output finale
    output_data = {

        # Questa prima grande sezione contiene il report analitico dei KPI
        "report_kpi_analitico": {

            # KPI 1: Come si dividono i costi totali che abbiamo speso?
            "1_Ripartizione_Dei_Costi": {
                # Il costo finale esatto calcolato da Gurobi (arrotondato a 2 decimali)
                "costo_totale_ottimizzato_euro": round(costo_operativo_reale, 2),
                # Quanto abbiamo pagato solo per affittare/far partire i camion
                "costo_fisso_attivazione_camion_euro": round(costo_linehaul, 2),
                # Che percentuale del costo totale rappresenta il costo dei camion?
                "percentuale_costo_fisso_sul_totale": round((costo_linehaul / costo_operativo_reale) * 100, 1),
                # Quanto abbiamo speso per muoverci (km) e per lo scarico/carico negli Hub
                "costo_variabile_e_handling_magazzino_euro": round(costo_routing_handling, 2),
                # Che percentuale del costo totale è dovuta a questi costi variabili?
                "percentuale_costo_variabile_sul_totale": round((costo_routing_handling / costo_operativo_reale) * 100, 1),
                "_nota": "I costi totali calcolati in questa sezione escludono le penalità artificiali per ritardo inserite nella funzione obiettivo."
            },

            # KPI 2: Quanto abbiamo fatto risparmiare all'azienda consolidando i pacchi?
            "2_Risparmio_Economico_Rispetto_A_Spedizioni_Dirette": {
                # Quanto avremmo speso mandando un camion dedicato per ogni singola merce
                "costo_stimato_senza_consolidamento_euro": round(costo_baseline, 2),
                # La percentuale di soldi risparmiati grazie al nostro Modello A
                "percentuale_di_risparmio_generata": round(risparmio_perc, 1),
                "_nota": "Confronto tra i costi operativi della rete e quelli in cui ogni merce viaggia su un LTL dedicato point-to-point.",
                "_range_ideale": "Positivo. In reti complesse, ci si aspetta un valore tra il 15% e il 40%."
            },

            # KPI 3: Quanto stiamo riempiendo i camion (Saturazione)?
            "3_Saturazione_Media_Veicoli_Load_Factor": {
                # Il numero esatto di camion che Gurobi ha deciso di mettere in strada
                "numero_totale_veicoli_fisici_utilizzati": totale_viaggi_camion,
                # Quanta percentuale di spazio nei camion è piena di merce (Load Factor)
                "percentuale_media_spazio_occupato_sui_camion": round(load_factor, 1),
                "_nota": "Rapporto tra l'unità di carico dei colli movimentati e la capacità massima dei veicoli attivati (Erera 2013).",
                "_range_ideale": "Tra il 75% e il 95%. Sotto il 70% indica eccesso di capacità o scarsa opportunità di consolidamento."
            },

            # KPI 4: Quante spedizioni diverse viaggiano insieme?
            "4_Tasso_Di_Consolidamento_Merci_Per_Camion": {
                # Il numero totale dei pacchi diviso il numero dei camion (più è alto, meglio è)
                "numero_medio_di_spedizioni_per_ogni_camion": round(consolidation_ratio, 2),
                "_nota": "Rapporto tra il numero di imbarchi totali e il numero di viaggi veicolo.",
                "_range_ideale": "> 1.5. Più il valore è alto, maggiore è la densità della rete e l'efficienza degli Hub."
            },

            # KPI 5: Quanto stiamo allungando la strada per passare dagli Hub?
            "5_Fattore_Di_Tortuosita_Allungamento_Percorso": {
                # Se è 1.20, vuol dire che facciamo il 20% di strada in più rispetto alla linea d'aria
                "moltiplicatore_distanza_rispetto_a_linea_d_aria": round(avg_circuity, 2),
                "_nota": "Misura di quanto il routing in rete allunga il viaggio fisico rispetto al percorso lineare diretto.",
                "_range_ideale": "Tra 1.0 e 1.4. Valori superiori a 1.5 indicano inefficienze topologiche marcate."
            },

            # KPI 6: Quante volte i pacchi vengono scaricati e ricaricati?
            "6_Tasso_Di_Trasbordo_Nei_Magazzini_Hub": {
                # La media matematica di quanti magazzini intercettano una merce
                "numero_medio_di_scali_intermedi_per_spedizione": round(avg_hubs, 2),
                # Una sotto-categoria per vedere esattamente quanti fanno scali
                "percentuale_distribuzione_topologica": {
                    # Percentuale di pacchi che non fa NESSUNO scalo (va diretto)
                    "percentuale_viaggi_diretti_zero_scali": round(zero_stop, 0),
                    # Percentuale di pacchi che fa ESATTAMENTE 1 scalo
                    "percentuale_viaggi_con_un_solo_scalo": round(one_stop, 0),
                    # Percentuale di pacchi che fa ESATTAMENTE 2 scali
                    "percentuale_viaggi_con_due_scali": round(two_stop, 0)
                },
                "_nota": "Frequenza con cui le merci subiscono operazioni di carico/scarico nei terminal intermedi."
            },

            # KPI 7: I famosi e temuti camion vuoti
            "7_Incidenza_Viaggi_A_Vuoto_Empty_Repositioning": {
                # Attualmente a zero, perché il bilanciamento è spento
                "percentuale_viaggi_a_vuoto": 0.0,
                # Una nota per ricordare perché è zero
                "nota_esplicativa": "Siamo nel Modello senza vincoli di flow-conservation. Il valore reale verrà calcolato nella Fase 4."
            },

            # KPI 8: Numeri tecnici sul solutore Gurobi e sui tempi di consegna
            "8_Rispetto_Dei_Tempi_E_Performance_Algoritmo": {
                # Quanti pacchi bucano la data di consegna imposta
                "numero_spedizioni_in_ritardo_sulla_due_date": late_deliveries,
                # Quanti secondi esatti ci ha messo Gurobi a trovare la soluzione
                "tempo_di_risoluzione_gurobi_in_secondi": round(model.Runtime, 3),
                # Quanto la soluzione trovata è vicina all'assoluta perfezione matematica (gap)
                "distanza_percentuale_dalla_soluzione_teorica_perfetta": round(model.MIPGap * 100, 4)
            }
        },

        # Seconda sezione principale del JSON: lista vuota pronta ad accogliere i camion attivati
        "servizi_camion_attivati": [],

        # Terza sezione principale del JSON: lista vuota pronta ad accogliere i percorsi scelti
        "merci_instradate_percorsi_scelti": []
    }

    # ----------------------------------------------------------------------
    # RIEMPIMENTO LISTA CAMION (Ciclo sulle variabili TAU scelte da Gurobi)
    # ----------------------------------------------------------------------
    for s_id in camion_attivati:
        # Prendo il numero effettivo di camion per questo servizio (es. 1, 2...)
        num_camion = int(tau[s_id].X)
        # Vado a leggere nel dizionario base quanto costava attivare questo servizio
        costo_singolo = servizi_db[s_id]['cost_activation']

        # Aggiungo alla lista "servizi_camion_attivati" un nuovo oggettino
        output_data["servizi_camion_attivati"].append({
            "id_del_servizio": s_id,  # Es. S_0785_PCMI
            "citta_di_partenza": servizi_db[s_id]['origin'],  # Es. PC
            "citta_di_arrivo": servizi_db[s_id]['destination'],  # Es. MI
            "orario_di_partenza": servizi_db[s_id]['dep_time'],  # Es. 18
            "orario_di_arrivo": servizi_db[s_id]['arr_time'],  # Es. 22
            "numero_camion_assegnati": num_camion,  # Es. 2
            "costo_totale_di_questa_tratta": round(num_camion * costo_singolo, 2)  # Es. 854.46
        })

    # ----------------------------------------------------------------------
    # RIEMPIMENTO LISTA MERCI (Ciclo sulle variabili X scelte da Gurobi)
    # ----------------------------------------------------------------------
    for p in percorsi_scelti:
        # Mi creo una lista "riassunto" partendo dal nodo di partenza del primissimo arco
        percorso_riassuntivo = [p['sequence'][0]['source']]
        # Guardo tutti gli archetti dentro la sequenza complessa
        for arco in p['sequence']:
            # Se l'arco è un movimento fisico del camion (e non una sosta in magazzino)...
            if arco['type'] == 'MOVE':
                # ...aggiungo la città di arrivo al mio riassunto
                percorso_riassuntivo.append(arco['target'])

        # IL VERO COSTO DI QUESTA MERCE È:
        # Costo unitario dei magazzinieri (hp) moltiplicato per i Pallet
        costo_handling_veri_per_i_pallet = p['hp'] * p['qty']

        # Aggiungo alla lista "merci_instradate_percorsi_scelti" un nuovo oggettino
        output_data["merci_instradate_percorsi_scelti"].append({
            "id_della_merce": p['k_id'],  # Es. K_031
            "quantita_in_pallet": p['qty'],  # Es. 12
            "tipo_di_topologia": p.get('topology', 'N/A'),  # Es. PC-MI-PV
            "costo_handling_totale_euro": round(costo_handling_veri_per_i_pallet, 2),
            "e_in_ritardo": p.get('is_late', False),  # Es. false
            "percorso_riassunto_facile_da_leggere": percorso_riassuntivo,  # Es. ["PC_12", "MI_22", "PV_08"]
            "sequenza_dettagliata_con_soste": p['sequence']  # Tutta la roba lunghissima generata prima
        })

    # ----------------------------------------------------------------------
    # SCRITTURA FISICA DEL FILE JSON SU DISCO
    # ----------------------------------------------------------------------
    # Apro (o creo se non esiste) il file col nome scelto in modalità 'w' (write)
    with open(NOME_FILE_OUTPUT, 'w') as f:
        # Usa json.dump per convertire il mio 'output_data' in testo formattato
        # 'indent=4' fa in modo che sia impaginato bello e leggibile
        json.dump(output_data, f, indent=4)

    # Stampo a schermo i messaggi di successo
    print(f" File salvato con successo: '{NOME_FILE_OUTPUT}'")
    print("Sei ufficialmente pronta per il Vehicle Routing!")

# Se invece Gurobi non è riuscito a trovare nessuna combinazione possibile...
else:
    # ...stampa che il problema non ha soluzione
    print("Nessuna soluzione trovata! Gurobi Status:", model.status)

