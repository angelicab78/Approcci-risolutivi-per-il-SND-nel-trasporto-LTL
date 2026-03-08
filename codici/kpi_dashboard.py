# ---------------------------------------------------------------------------
# NOME FILE: kpi_dashboard.py
# DESCRIZIONE:
# Estractor massivo dei KPI e generatore di plot statistici per la
# Network Sensitivity Analysis.
# ---------------------------------------------------------------------------

import json  # Importa il modulo nativo per i file di testo formattati in JSON
import os  # Importa il modulo del sistema operativo
import matplotlib.pyplot as plt  # Importa la libreria principale per la creazione di grafici 2D e la rinomina 'plt' per comodità

CASI = [32, 48, 80, 160, 240,300]  # Crea una lista (array) contenente i vari scenari che vogliamo analizzare
FILE_TEMPLATE = "risoluzione_CASO{}.json"

risparmio = []  # Inizializza una lista vuota che conterrà le percentuali di risparmio (Cost Savings) estratte dai vari JSON
load_factor = []  # Inizializza una lista vuota per immagazzinare le percentuali di saturazione dei veicoli (Load Factor)
consolidamento = []  # Inizializza una lista vuota per salvare i dati sul numero medio di spedizioni per ogni camion
perc_zero_scali = []  # Inizializza una lista vuota per la percentuale di merci che non passano per nessun Hub (viaggio diretto)
perc_uno_scalo = []  # Inizializza una lista vuota per la percentuale di merci che fanno uno scalo in Hub
perc_due_scali = []  # Inizializza una lista vuota per la percentuale di merci che fanno due scali in Hub

casi_validi = []  # Inizializza una lista vuota per ricordarci quali file JSON abbiamo effettivamente trovato e letto

circuity = []
costo_base_eur = []
costo_ottimo_eur = []
perc_costo_fisso = []
perc_costo_var = []

print("Estrazione dati dai JSON...")  # Stampa un messaggio in console per informare l'utente che il processo è iniziato

for caso in CASI:  # Inizia un ciclo for che itera su ogni singolo numero presente nella lista CASI definita in alto
    file_name = FILE_TEMPLATE.format(caso)  # Genera il nome effettivo del file
    if not os.path.exists(file_name):  # Controlla fisicamente sul disco se il file generato alla riga precedente NON esiste
        print(f"[!] File {file_name} mancante, saltato.")
        continue  # Usa l'istruzione 'continue' per saltare tutto il resto del ciclo e passare direttamente al numero/caso successivo

    with open(file_name,'r') as f:  # Usa il context manager 'with' per aprire il file in modalità sola lettura ('r')
        data = json.load(f)["report_kpi_analitico"]  # Carica l'intero JSON ma estrae e salva nella variabile 'data' SOLO "report_kpi_analitico"

    casi_validi.append(str(caso))  # Aggiunge il numero del caso corrente (convertito in stringa per i grafici) alla lista dei file trovati con successo
    risparmio.append(data["2_Risparmio_Economico_Rispetto_A_Spedizioni_Dirette"]["percentuale_di_risparmio_generata"])
    load_factor.append(data["3_Saturazione_Media_Veicoli_Load_Factor"]["percentuale_media_spazio_occupato_sui_camion"])
    consolidamento.append(data["4_Tasso_Di_Consolidamento_Merci_Per_Camion"][ "numero_medio_di_spedizioni_per_ogni_camion"])

    topologia = data["6_Tasso_Di_Trasbordo_Nei_Magazzini_Hub"]["percentuale_distribuzione_topologica"]
    perc_zero_scali.append(topologia["percentuale_viaggi_diretti_zero_scali"])
    perc_uno_scalo.append(topologia["percentuale_viaggi_con_un_solo_scalo"])
    perc_due_scali.append(topologia["percentuale_viaggi_con_due_scali"])

    circuity.append(data["5_Fattore_Di_Tortuosita_Allungamento_Percorso"]["moltiplicatore_distanza_rispetto_a_linea_d_aria"])
    costo_base_eur.append(data["2_Risparmio_Economico_Rispetto_A_Spedizioni_Dirette"]["costo_stimato_senza_consolidamento_euro"])
    costo_ottimo_eur.append(data["1_Ripartizione_Dei_Costi"]["costo_totale_ottimizzato_euro"])
    perc_costo_fisso.append(data["1_Ripartizione_Dei_Costi"]["percentuale_costo_fisso_sul_totale"])
    perc_costo_var.append(data["1_Ripartizione_Dei_Costi"]["percentuale_costo_variabile_sul_totale"])

if not casi_validi:  # Dopo aver controllato tutti i numeri, verifica se la lista dei file validi è rimasta completamente vuota
    print("Errore fatale: Nessun dato disponibile per il plot.")  # Se sì, avvisa l'utente che non c'è materiale per fare i grafici
    exit(1)  # Termina l'esecuzione dell'intero programma restituendo un codice di errore '1' al sistema operativo

# 1. Grafico Economie di Scala (Line Chart)
plt.figure(figsize=(9, 5))
# Convertiamo le stringhe in veri numeri per dare la giusta spaziatura sull'asse X
asse_x_numerico = [int(c) for c in casi_validi]
plt.plot(asse_x_numerico, risparmio, marker='o', color='#2ca02c', linewidth=2, markersize=8)
plt.title("Economie di Scala: Impatto della Densità di Rete sul Cost Savings", fontsize=12, fontweight='bold')
plt.xlabel("Volume di Domanda (Numero di Merci)")
plt.ylabel("Risparmio Logistico (%)")
# Ancoriamo l'asse Y allo 0!
limite_max_y = max(risparmio) + 15
plt.ylim(0, limite_max_y)
# Forziamo le etichette dell'asse X a mostrare esattamente i casi di test
plt.xticks(asse_x_numerico, casi_validi)
plt.grid(True, linestyle='--', alpha=0.6)
# Sistemiamo i numeretti sopra i pallini per adattarli alla nuova scala
for i, v in enumerate(risparmio):
    plt.text(asse_x_numerico[i], v + (limite_max_y * 0.03), f"{v}%", ha='center', fontsize=9, fontweight='bold')
plt.savefig("plot_1_cost_savings.png", dpi=300, bbox_inches='tight')
plt.close()

# 2. Grafico Saturazione Flotta (Bar Chart con Linea di Trend)
plt.figure(figsize=(9, 5))
plt.bar(casi_validi, load_factor, color='#fdae61', edgecolor='black', alpha=0.8)
plt.plot(casi_validi, load_factor, marker='o', color='#d73027', linewidth=2)
plt.title("Trend di Saturazione Veicoli (Load Factor)", fontsize=12,fontweight='bold')
plt.xlabel("Volume di Domanda (Numero di Merci)")
plt.ylabel("Capacità Occupata (%)")
plt.ylim(0, max(load_factor) + 15)
plt.grid(axis='y', linestyle='--', alpha=0.6)
for i, v in enumerate(load_factor):  # Ciclo di enumerazione per stampare i numeretti sulle colonne
    plt.text(i, v + 2, f"{v}%", ha='center', fontweight='bold')
plt.savefig("plot_2_load_factor.png", dpi=300, bbox_inches='tight')  # Salva la seconda figura come immagine PNG HQ
plt.close()  # Svuota la memoria per preparare il terzo e ultimo grafico

# 3. Grafico Topologia Rete (Stacked Bar Chart)
plt.figure(figsize=(9, 5))
plt.bar(casi_validi, perc_zero_scali, label='Diretto (0 Hub)', color='#1a9850',  edgecolor='white')
plt.bar(casi_validi, perc_uno_scalo, bottom=perc_zero_scali, label='1 Hub', color='#fdae61',  edgecolor='white')
plt.bar(casi_validi, perc_due_scali, bottom=[i + j for i, j in zip(perc_zero_scali, perc_uno_scalo)], label='2 Hubs',
        color='#d73027',edgecolor='white')
plt.title("Evoluzione dell'Instradamento al Crescere del Consolidamento", fontsize=12,
          fontweight='bold')  # Titolo del grafico della topologia
plt.xlabel("Volume di Domanda (Numero di Merci)")
plt.ylabel("Proporzione di Spedizioni (%)")
plt.legend(loc='upper right', bbox_to_anchor=(1.25,1))
plt.savefig("plot_3_routing_topology.png", dpi=300,
            bbox_inches='tight')  # Esporta e salva anche quest'ultima immagine PNG
plt.close()  # Svuota la memoria chiudendo l'oggetto plt corrente

# 4. Grafico Trade-off Logistico (Consolidamento vs Tortuosità - Doppio Asse)
fig, ax1 = plt.subplots(figsize=(9, 5))
ax2 = ax1.twinx() # Crea il secondo asse Y

line1 = ax1.plot(casi_validi, consolidamento, marker='s', color='#2b83ba', linewidth=2, label='Spedizioni per Camion')
line2 = ax2.plot(casi_validi, circuity, marker='^', color='#d73027', linewidth=2, linestyle='--', label='Circuity Factor (Allungamento)')

ax1.set_xlabel("Volume di Domanda (Numero di Merci)")
ax1.set_ylabel("Tasso di Consolidamento (Merci/Veicolo)", color='#2b83ba', fontweight='bold')
ax2.set_ylabel("Circuity Factor (x volte la linea d'aria)", color='#d73027', fontweight='bold')
plt.title("Il Trade-off: Consolidamento vs. Tortuosità del Percorso", fontsize=12, fontweight='bold')
ax1.grid(True, linestyle=':', alpha=0.6)

# Unisce le legende dei due assi
lines = line1 + line2
labels = [l.get_label() for l in lines]
ax1.legend(lines, labels, loc='upper left')
plt.savefig("plot_4_tradeoff.png", dpi=300, bbox_inches='tight')
plt.close()


# 5. La Forbice dei Costi Assoluti (Area Chart)
plt.figure(figsize=(9, 5))
plt.plot(casi_validi, costo_base_eur, marker='o', color='#d73027', linewidth=2, label='Costo Baseline (Point-to-Point)')
plt.plot(casi_validi, costo_ottimo_eur, marker='o', color='#1a9850', linewidth=2, label='Costo Ottimizzato (Hub & Spoke)')
# Colora l'area tra le due curve per evidenziare i "soldi salvati"
plt.fill_between(casi_validi, costo_base_eur, costo_ottimo_eur, color='#a6d96a', alpha=0.3, label='Capitale Risparmiato')

plt.title("Evoluzione Economica: Apertura della Forbice di Risparmio", fontsize=12, fontweight='bold')
plt.xlabel("Volume di Domanda (Numero di Merci)")
plt.ylabel("Spesa Logistica Totale (€)")
plt.legend(loc='upper left')
plt.grid(True, linestyle='--', alpha=0.6)
plt.savefig("plot_5_cost_gap.png", dpi=300, bbox_inches='tight')
plt.close()


# 6. Lo Shift Strutturale: Fissi vs Variabili (100% Stacked Bar)
plt.figure(figsize=(9, 5))
plt.bar(casi_validi, perc_costo_fisso, label='Costi Fissi Linehaul (Motrici)', color='#4575b4', edgecolor='white')
plt.bar(casi_validi, perc_costo_var, bottom=perc_costo_fisso, label='Costi Handling (Magazzino)', color='#f46d43', edgecolor='white')

plt.title("Shift Strutturale: Trasporto vs. Magazzinaggio", fontsize=12, fontweight='bold')
plt.xlabel("Volume di Domanda (Numero di Merci)")
plt.ylabel("Ripartizione % del Costo Totale")
plt.legend(loc='upper right', bbox_to_anchor=(1.35, 1))

# Aggiunge i numeretti percentuali al centro delle barre
for i in range(len(casi_validi)):
    plt.text(i, perc_costo_fisso[i] / 2, f"{perc_costo_fisso[i]}%", ha='center', color='white', fontweight='bold')
    plt.text(i, perc_costo_fisso[i] + (perc_costo_var[i] / 2), f"{perc_costo_var[i]}%", ha='center', color='black', fontweight='bold')

plt.savefig("plot_6_cost_structure.png", dpi=300, bbox_inches='tight')
plt.close()

print(
    "Plotting completato: 6 grafici salvati nella directory corrente.")

