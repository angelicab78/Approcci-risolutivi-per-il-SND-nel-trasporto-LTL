# Service Network Design per rete Hub & Spoke nel Nord Italia

Questo repository contiene una pipeline **end-to-end** per costruire, analizzare e visualizzare una rete logistica **spazio-temporale** nel Nord Italia.

L’idea generale è questa:

1. si genera un’istanza di test con nodi, merci e parametri operativi;
2. si costruisce il **grafo spazio-temporale** e l’elenco dei servizi camion candidati;
3. si generano i **percorsi candidati** per ogni merce;
4. si risolve un modello di ottimizzazione con **Gurobi**;
5. si esportano KPI logistici e routing finale;
6. si producono una **mappa interattiva HTML** e, opzionalmente, grafici multi-scenario.

## Cosa fanno i 6 file

### 1) `instance_generator.py`
Genera il file di istanza `istanza_NordItalia_CASO{CASO_ID}.json`.

Contiene:
- i nodi fisici della rete (4 HUB + 12 SPOKE) con coordinate reali;
- i parametri globali del problema;
- la definizione della flotta;
- l’elenco delle commodities;
- l’eventuale elenco dei veicoli fisici, se la flotta è finita.

### 2) `graph_builder.py`
Legge l’istanza e costruisce:
- `grafo_NordItalia.json` → grafo spazio-temporale per il path generator;
- `servizi_NordItalia.json` → servizi camion candidati per il solver;
- `matrice_debug_NordItalia.json` → file di debug con metadati, nodi e matrice tempi/distanze.

### 3) `path_generator.py`
Legge istanza + grafo e genera:
- `percorsi_candidati_CASO{CASO_ID}.json`

Per ogni commodity produce un set di percorsi ammissibili con:
- sequenza completa degli archi;
- costo totale;
- costo marginale unitario `hp`;
- topologia del percorso;
- ritardo sì/no;
- numero di hub intermedi.

### 4) `solver_kpi.py`
Legge:
- `istanza_NordItalia_CASO{CASO_ID}.json`
- `servizi_NordItalia.json`
- `percorsi_candidati_CASO{CASO_ID}.json`

e risolve un modello **path-based** con Gurobi.

Produce:
- `risoluzione_CASO{CASO_ID}_A.json`

Dentro ci sono:
- KPI analitici;
- servizi camion attivati;
- percorsi scelti per ogni merce.

### 5) `map_visualizer.py`
Legge l’istanza e il file di risoluzione e genera:
- `Mappa_Rete_CASO{CASO_ID}_A.html`

La mappa mostra:
- rete fisica aggregata;
- saturazione delle tratte;
- nodi con dimensione proporzionale al traffico;
- tratte inefficienti;
- track & trace di un campione del 20% delle merci.

### 6) `kpi_dashboard.py`
Legge più file di risoluzione e genera 6 grafici PNG per la **Network Sensitivity Analysis**.

---

## Ordine corretto di esecuzione

L’ordine giusto è questo:

```bash
python instance_generator.py
python graph_builder.py
python path_generator.py
python solver_kpi.py
python map_visualizer.py
```

Solo dopo aver prodotto **più casi** ha senso lanciare:

```bash
python kpi_dashboard.py
```

## Flusso dati completo

```text
instance_generator.py
    -> istanza_NordItalia_CASO{ID}.json

graph_builder.py
    <- istanza_NordItalia_CASO{ID}.json
    -> grafo_NordItalia.json
    -> servizi_NordItalia.json
    -> matrice_debug_NordItalia.json

path_generator.py
    <- istanza_NordItalia_CASO{ID}.json
    <- grafo_NordItalia.json
    -> percorsi_candidati_CASO{ID}.json

solver_kpi.py
    <- istanza_NordItalia_CASO{ID}.json
    <- servizi_NordItalia.json
    <- percorsi_candidati_CASO{ID}.json
    -> risoluzione_CASO{ID}_A.json

map_visualizer.py
    <- istanza_NordItalia_CASO{ID}.json
    <- risoluzione_CASO{ID}_A.json
    -> Mappa_Rete_CASO{ID}_A.html

kpi_dashboard.py
    <- più file di risoluzione
    -> plot_1_cost_savings.png
    -> plot_2_load_factor.png
    -> plot_3_routing_topology.png
    -> plot_4_tradeoff.png
    -> plot_5_cost_gap.png
    -> plot_6_cost_structure.png
```

---

## Requisiti

## Versione Python
Consigliato **Python 3.10+**.

## Librerie necessarie

### Standard library
Usate direttamente dai file:
- `json`
- `math`
- `os`
- `sys`
- `time`
- `random`
- `itertools`
- `heapq`
- `datetime`
- `colorsys`
- `collections`

### Librerie esterne
Da installare:
- `gurobipy`
- `folium`
- `branca`
- `matplotlib`

### Installazione base
```bash
pip install folium branca matplotlib gurobipy
```

> **Nota importante su Gurobi:** `solver_kpi.py` richiede una installazione funzionante di **Gurobi** e una licenza valida. Senza Gurobi il solver non parte.

---

## Struttura logica del progetto

## Modello concettuale
La pipeline lavora su tre livelli:

1. **Rete fisica**  
   Città HUB e SPOKE con coordinate, orari e handling.

2. **Rete spazio-temporale**  
   Ogni nodo fisico viene espanso in nodi tipo `MI_08`, `TO_21`, ecc.

3. **Ottimizzazione path-based**  
   Per ogni merce si generano più percorsi candidati e poi il solver sceglie:
   - quali servizi camion attivare (`tau`);
   - quale percorso assegnare a ogni merce (`x`).

---

## Come configurare un nuovo caso

Questa è la parte più importante per chi scarica il repository.

## Regola n. 1: sincronizza il `CASO_ID`
Quasi tutti gli script usano un `CASO_ID` hardcoded in testa al file.

Devi allinearlo manualmente nei file che lo usano:
- `instance_generator.py`
- `graph_builder.py`
- `path_generator.py`
- `solver_kpi.py`
- `map_visualizer.py`

Esempio:
```python
CASO_ID = ("300")
```

Se vuoi lavorare sul caso 300, imposta **300 in tutti questi file**.

### Attenzione
Nel codice caricato i `CASO_ID` **non sono tutti uguali**:
- alcuni file sono impostati su `32`;
- altri su `300`.

Se non li sincronizzi, la pipeline legge file di casi diversi e i risultati diventano incoerenti oppure saltano con `FileNotFoundError`.

---

## Regola n. 2: i file `grafo_NordItalia.json` e `servizi_NordItalia.json` non hanno il caso nel nome
Questo significa che:
- vengono **sovrascritti** a ogni esecuzione di `graph_builder.py`;
- non puoi tenere più grafi diversi distinti senza rinominarli o spostarli.

Quindi, se cambi caso o cambi parametri di rete/flotta/orari:
1. rigenera l’istanza;
2. rigenera il grafo;
3. rigenera i percorsi;
4. poi lancia il solver.

Non riutilizzare vecchi `grafo_NordItalia.json` o `servizi_NordItalia.json` con un’istanza nuova.

---

## Regola n. 3: esegui sempre tutto nella stessa cartella
Gli script lavorano con **path relativi** e non creano directory dedicate.  
Quindi:
- metti i `.py` nella stessa cartella;
- eseguili da lì;
- lascia nella stessa cartella anche i `.json`, `.html` e `.png` generati.

---

## Parametri che puoi cambiare davvero

## A) Parametri scenario in `instance_generator.py`

### `CASO_ID`
Decide il nome del file di output:
```python
CASO_ID = ("300")
```

### `SEED_123`
Controlla la riproducibilità della generazione casuale:
```python
SEED_123 = 123
```

### `num_spedizioni_richieste`
Dentro `genera_commodities()` trovi:
```python
num_spedizioni_richieste = 300
```

Questo è il punto principale da cambiare se vuoi fare casi diversi:
- 32
- 48
- 80
- 160
- 240
- 300
- oppure altri valori

### Parametri globali nel template JSON
Dentro `get_template_data()` puoi modificare:

```python
"orizzonte_temporale": 24
"time_step_minuti": 60
"max_veicoli_disponibili": -1
"ritorno_obbligatorio": False
"penalita_ritardo_unitario": 1000
"costo_stoccaggio_orario": 0.05
"max_hubs_visitabili": 2
"tolleranza_ritardo_h": 0
"num_percorsi_da_generare": 20
```

### Cosa significano
- `orizzonte_temporale`: orizzonte del grafo; 24 = un giorno, 168 = una settimana.
- `time_step_minuti`: granularità temporale; qui è 1 ora.
- `max_veicoli_disponibili`:
  - `-1` = flotta infinita;
  - `> 0` = flotta finita.
- `ritorno_obbligatorio`:
  - `True` = il veicolo deve tornare al nodo iniziale;
  - `False` = `end_node = null`.
- `penalita_ritardo_unitario`: penalità fissa per percorso in ritardo.
- `costo_stoccaggio_orario`: costo di attesa in magazzino.
- `max_hubs_visitabili`: numero massimo di hub intermedi nei percorsi.
- `tolleranza_ritardo_h`: ritardo ammesso oltre la due date.
- `num_percorsi_da_generare`: quanti percorsi finali tenere per commodity.

### Parametri veicolo
Sempre in `get_template_data()` puoi modificare:
```python
"capacita_qty": 33
"velocita_media_kmh": 60.0
"fisso_attivazione": 300.0
"variabile_km": 1.5
"handling_hub": 5.0
"handling_spoke": 15.0
"max_driving_time_h": 9
"riposo_min_h": 11
```

Questi parametri impattano:
- costi;
- tempo di percorrenza;
- capacità;
- numero di pause;
- struttura del grafo;
- soluzione del solver.

### Nodi, orari, handling
In `get_nodi_nord_italia()` puoi cambiare:
- coordinate;
- tipo (`HUB` / `SPOKE`);
- `handling_min`;
- `apertura_h`;
- `chiusura_h`.

Default attuale:
- HUB: `handling_min = 30`, `0-24`
- SPOKE: `handling_min = 90`, `8-20`

---

## B) Politiche di rete in `graph_builder.py`

In testa al file ci sono policy strategiche molto importanti:

```python
POLICY_INBOUND_START_H = 12
POLICY_OUTBOUND_WINDOW_MIN = -1
POLICY_OUTBOUND_WINDOW_MAX = 5

LINEHAUL_NIGHT_START = 21
LINEHAUL_NIGHT_END = 6
LINEHAUL_DAY_SLOTS = [9, 12, 15, 18]
```

### Effetto pratico
- `POLICY_INBOUND_START_H`: limita le partenze da SPOKE verso HUB.
- `POLICY_OUTBOUND_WINDOW_MIN/MAX`: accetta solo arrivi HUB→SPOKE in una finestra coerente con l’apertura dello spoke.
- `LINEHAUL_*`: decide in quali slot orari sono ammessi gli archi HUB→HUB.
- `LINEHAUL_DAY_SLOTS`: riduce l’esplosione combinatoria delle partenze diurne.

### Regola molto importante
I viaggi **SPOKE → SPOKE diretti** sono bloccati:
```python
if src_type == "SPOKE" and dst_type == "SPOKE":
    return False
```

Quindi, se una merce parte da uno spoke e va a un altro spoke, il path generator sarà costretto a passare tramite almeno un HUB.

### Altra cosa importante
Per gli archi `MOVE`, il builder salva due costi:
- `cost` = costo con bias euristico (sconto 20% sugli HUB→HUB);
- `true_cost` = costo reale.

Questo è voluto:
- `path_generator.py` usa `cost` per guidare la ricerca;
- il solver usa `cost_activation` derivato dal `true_cost`, quindi ottimizza con il costo reale.

---

## C) Parametri del `path_generator.py`

### `COST_DEVIATION_CUTOFF`
Dentro `PathGenerator.__init__()` trovi:
```python
self.COST_DEVIATION_CUTOFF = 2.0
```

Vuol dire che vengono accettati percorsi fino al **100% più costosi** del best path.

> Nota: il commento richiama letteratura con cutoff 1.2, ma il valore attuale nel codice è **2.0**.

### `TARGET_PATHS`
Preso dal JSON:
```python
"num_percorsi_da_generare"
```

### `MAX_INTERMEDIATE_STOPS`
Preso dal JSON:
```python
"max_hubs_visitabili"
```

### `TOLERANCE`
Preso dal JSON:
```python
"tolleranza_ritardo_h"
```

### Limiti interni della ricerca
Nel metodo `find_paths_for_commodity()`:
```python
RAW_SEARCH_LIMIT = 500
MAX_ITERATIONS = 200000
```

Servono a evitare esplosione combinatoria o loop troppo lunghi.

### Logica di selezione finale
Il path generator:
1. genera molti percorsi grezzi;
2. ricalcola `hp` e `total_cost`;
3. filtra per deviazione dal best path;
4. raggruppa per topologia;
5. riempie il basket finale favorendo la topologia migliore;
6. poi diversifica sulle topologie alternative.

In pratica:
- il **60%** degli slot viene riservato alla topologia migliore;
- gli altri slot vengono riempiti con varietà geografica/temporale.

---

## D) Parametri del solver in `solver_kpi.py`

### Gap di ottimalità
```python
model.Params.MIPGap = 0.022
```

Quindi il solver può fermarsi a **2.2% di gap**.

### Time limit
Nel codice c’è ma è commentato:
```python
# model.Params.TimeLimit = 1200
```

Se vuoi limitarne il runtime, lo puoi attivare.

### Vincoli attivi
- **Single Path**: ogni commodity sceglie un solo percorso.
- **Capacità**: la somma dei pallet su un servizio non supera `capacità camion × tau`.

### Vincolo non attivo
Il commento dice esplicitamente che il vincolo di bilanciamento veicoli / flow conservation è **disattivato**.

Conseguenza:
- i KPI sui viaggi a vuoto nel solver sono messi a `0.0` per convenzione;
- il valore reale andrebbe calcolato in una fase successiva di vehicle routing.

---

## E) Parametri del visualizzatore in `map_visualizer.py`

### Campionamento merci
```python
random.seed(42)
numero_da_estrarre = max(1, int(len(tutte_le_merci) * 0.20))
```

Quindi:
- campiona il 20% delle merci;
- il campione è stabile tra esecuzioni.

### Soglie colore saturazione
- rosso: `> 85%`
- arancione: `50% - 85%`
- verde: `< 50%`

### Inefficienze
Le tratte con saturazione `< 50%` vengono duplicate in un layer apposito di inefficienza.

---

## F) Parametri del dashboard multi-caso in `kpi_dashboard.py`

In testa al file:
```python
CASI = [32, 48, 80, 160, 240, 300]
FILE_TEMPLATE = "risoluzione_CASO{}.json"
```

### Cosa cambiare
- `CASI` se vuoi analizzare altri volumi;
- `FILE_TEMPLATE` se i tuoi file si chiamano diversamente.

### Attenzione importante
Il solver salva:
```text
risoluzione_CASO{ID}_A.json
```

Il dashboard cerca invece:
```text
risoluzione_CASO{ID}.json
```

Quindi, **così com’è, il dashboard non trova i file del solver** a meno che tu:
1. rinomini i JSON di output, oppure
2. modifichi `FILE_TEMPLATE` in:
```python
FILE_TEMPLATE = "risoluzione_CASO{}_A.json"
```

---

## Come lanciare un caso singolo

Esempio: vuoi eseguire il **caso 300**.

## Passo 1
Metti `CASO_ID = ("300")` in:
- `instance_generator.py`
- `graph_builder.py`
- `path_generator.py`
- `solver_kpi.py`
- `map_visualizer.py`

## Passo 2
In `instance_generator.py`, imposta:
```python
num_spedizioni_richieste = 300
```

## Passo 3
Lancia:
```bash
python instance_generator.py
python graph_builder.py
python path_generator.py
python solver_kpi.py
python map_visualizer.py
```

## File finali attesi
Dovresti trovarti almeno questi file:
- `istanza_NordItalia_CASO300.json`
- `grafo_NordItalia.json`
- `servizi_NordItalia.json`
- `matrice_debug_NordItalia.json`
- `percorsi_candidati_CASO300.json`
- `risoluzione_CASO300_A.json`
- `Mappa_Rete_CASO300_A.html`

---

## Come creare più casi per sensitivity analysis

Esempio classico: casi `[32, 48, 80, 160, 240, 300]`.

Per ogni valore:
1. imposta `CASO_ID`;
2. imposta `num_spedizioni_richieste` coerente;
3. esegui tutta la pipeline fino a `solver_kpi.py`;
4. conserva il file di risoluzione del caso.

Poi:
1. modifica `kpi_dashboard.py`;
2. allinea `FILE_TEMPLATE` a `_A`;
3. lancia:
```bash
python kpi_dashboard.py
```

---

## Output prodotti da ogni script

## `instance_generator.py`
Output:
- `istanza_NordItalia_CASO{ID}.json`

Contiene:
- `file_data`
- `parametri_globali`
- `fleet_types`
- `nodi`
- `commodities`
- `vehicles`

## `graph_builder.py`
Output:
- `grafo_NordItalia.json`
- `servizi_NordItalia.json`
- `matrice_debug_NordItalia.json`

### `grafo_NordItalia.json`
Lista di archi del grafo espanso.  
Ogni arco può essere:
- `HOLD`
- `HOLD_LONG`
- `MOVE`

### `servizi_NordItalia.json`
Lista dei servizi camion candidati per Gurobi.  
Campi tipici:
- `id`
- `tipo_flusso`
- `origin`
- `destination`
- `dep_time`
- `arr_time`
- `duration_h`
- `cost_activation`
- `km`
- `graph_arc_source`
- `graph_arc_target`

### `matrice_debug_NordItalia.json`
File diagnostico con:
- metadati;
- statistiche di generazione;
- nodi fisici;
- nodi spazio-temporali;
- matrice distanze/tempi.

## `path_generator.py`
Output:
- `percorsi_candidati_CASO{ID}.json`

Struttura:
- `statistiche`
- `risultati_commodities`

Per ogni commodity salva una lista di percorsi con campi come:
- `sequence`
- `search_cost`
- `arrival_time`
- `arrival_h`
- `days_later`
- `num_hubs`
- `is_late`
- `topology`
- `hp`
- `total_cost`

## `solver_kpi.py`
Output:
- `risoluzione_CASO{ID}_A.json`

Struttura:
- `report_kpi_analitico`
- `servizi_camion_attivati`
- `merci_instradate_percorsi_scelti`

## `map_visualizer.py`
Output:
- `Mappa_Rete_CASO{ID}_A.html`

## `kpi_dashboard.py`
Output:
- `plot_1_cost_savings.png`
- `plot_2_load_factor.png`
- `plot_3_routing_topology.png`
- `plot_4_tradeoff.png`
- `plot_5_cost_gap.png`
- `plot_6_cost_structure.png`

---

## KPI calcolati dal solver

Nel JSON finale il solver esporta 8 blocchi KPI:

1. **Ripartizione dei costi**
2. **Risparmio economico rispetto a spedizioni dirette**
3. **Saturazione media veicoli**
4. **Tasso di consolidamento merci per camion**
5. **Fattore di tortuosità**
6. **Tasso di trasbordo nei magazzini hub**
7. **Incidenza viaggi a vuoto**
8. **Rispetto dei tempi e performance algoritmo**

### Come interpreta i costi
Il solver separa:
- costo fisso di attivazione camion;
- costo variabile/handling;
- penalità di ritardo.

Le penalità di ritardo vengono usate nella funzione obiettivo, ma il report KPI “ripulisce” il costo operativo reale togliendo le penalità artificiali.

---

## Assunzioni modellistiche importanti

Prima di usare il codice, è bene sapere che questo repository fa alcune scelte precise:

- flotta omogenea;
- granularità temporale di 1 ora;
- nodi HUB aperti 24/7;
- nodi SPOKE con apertura diurna;
- SPOKE→SPOKE diretto vietato;
- ritardi gestiti con penalità;
- bilanciamento veicoli non modellato nel solver;
- campionamento visuale del 20% delle merci nella mappa;
- molti input sono hardcoded nei file, non passati da CLI.

---

## Limitazioni e cose da sapere prima di usarlo

## 1) I file non usano una configurazione centralizzata
Ogni script ha variabili hardcoded in testa.  
Quindi il setup richiede attenzione manuale.

## 2) Non c’è `requirements.txt`
Le dipendenze vanno installate a mano.

## 3) Gurobi è obbligatorio
Senza `gurobipy` e licenza valida, `solver_kpi.py` non funziona.

## 4) I file di grafo/servizi vengono sovrascritti
Questo può creare confusione tra casi diversi.

## 5) `kpi_dashboard.py` ha un naming non allineato col solver
Va corretto o usando rename dei file o modificando `FILE_TEMPLATE`.

## 6) Il layer ritardi nella mappa è dichiarato ma non popolato
Nel file esiste `layer_ritardi`, ma nel codice attuale non vengono aggiunti elementi a quel layer.  
Quindi la legenda/allarme ritardi è prevista, ma la parte grafica non è ancora completata.

## 7) `map_visualizer.py` non usa davvero la CLI
C’è una riga commentata per leggere `sys.argv`, ma il file usa un `CASO_ID` fisso hardcoded.

---

## Errori tipici e come risolverli

## `FileNotFoundError`
Causa più probabile:
- `CASO_ID` non allineato tra i file;
- hai lanciato gli script nell’ordine sbagliato;
- mancano i JSON intermedi.

### Soluzione
Controlla:
1. che tutti gli script puntino allo stesso caso;
2. che il file richiesto esista davvero;
3. che la pipeline sia stata eseguita nell’ordine corretto.

---

## `solver_kpi.py` non parte
Causa più probabile:
- Gurobi non installato;
- licenza Gurobi assente o non attiva.

### Soluzione
Verifica installazione e licenza Gurobi.

---

## `kpi_dashboard.py` non trova i file`
Causa più probabile:
- usa `risoluzione_CASO{}.json` invece di `risoluzione_CASO{}_A.json`.

### Soluzione
Modifica:
```python
FILE_TEMPLATE = "risoluzione_CASO{}_A.json"
```

---

## `map_visualizer.py` non mostra nulla di utile
Causa più probabile:
- manca `risoluzione_CASO{ID}_A.json`;
- il solver non ha trovato soluzione;
- il caso corrente non è lo stesso dei file caricati.