#!/usr/bin/env python3
"""
Gera o Plano de Trabalho da Gerência de Operações (visão Gantt gerencial).

Uso:
    python3 build_plano_trabalho.py Atividades_AAAA-MM-DD.xlsx
    python3 build_plano_trabalho.py Atividades.xlsx -o plano_trabalho_operacoes.html
    python3 build_plano_trabalho.py Atividades.xlsx --top-por-ativo 10

Com --top-por-ativo N, os N escopos de maior custo de cada ativo vêm marcados no
plano gerencial na primeira abertura (quem já tem seleção salva no navegador não
é afetado) e é gerado um selecao_top<N>_por_ativo.json para importar.

Lê a aba "Data" da planilha de escopos, mantém apenas os escopos com status
Aprovado / Em Análise / Aprovação Pendente, consolida os ativos
(Peregrino = FPSO + Plat A/B/C; Cluster TBMT = FPSO Bravo + Polvo A) e injeta
os dados no template HTML (plano_trabalho_template.html), produzindo um
arquivo único e autocontido.

Requer: pandas, openpyxl.
"""
import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import pandas as pd

AQUI = Path(__file__).resolve().parent
TEMPLATE = AQUI / "plano_trabalho_template.html"
SAIDA_PADRAO = AQUI / "plano_trabalho_operacoes.html"

STATUS_ACEITOS = {
    "aprovado": "Aprovado",
    "em análise": "Em análise",
    "aprovação pendente": "Aprovação pendente",
}

MESES = ["Jan", "Fev", "Mar", "Abr", "Maio", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez"]

# (palavra-chave no nome do ativo na planilha) -> (código do ativo, código da unidade)
# A ordem importa: a primeira chave encontrada vence.
MAPA_ATIVOS = [
    ("PLAT A", ("PEREGRINO", "PER_A")),
    ("PLAT B", ("PEREGRINO", "PER_B")),
    ("PLAT C", ("PEREGRINO", "PER_C")),
    ("PEREGRINO", ("PEREGRINO", "PER_FPSO")),
    ("BRAVO", ("TBMT", "BRAVO")),
    ("POLVO", ("TBMT", "POLVO_A")),
    ("FORTE", ("FORTE", "FORTE")),
    ("FRADE", ("FRADE", "FRADE")),
]

ATIVOS = [
    {"cod": "FRADE", "nome": "FPSO Frade"},
    {"cod": "FORTE", "nome": "FPSO Forte"},
    {"cod": "PEREGRINO", "nome": "Peregrino"},
    {"cod": "TBMT", "nome": "Cluster TBMT"},
]

UNIDADES = [
    {"cod": "FRADE", "ativo": "FRADE", "nome": "FPSO Frade", "curto": "FRADE"},
    {"cod": "FORTE", "ativo": "FORTE", "nome": "FPSO Forte", "curto": "FORTE"},
    {"cod": "PER_FPSO", "ativo": "PEREGRINO", "nome": "FPSO Peregrino", "curto": "P-FPSO"},
    {"cod": "PER_A", "ativo": "PEREGRINO", "nome": "Peregrino A", "curto": "P-A"},
    {"cod": "PER_B", "ativo": "PEREGRINO", "nome": "Peregrino B", "curto": "P-B"},
    {"cod": "PER_C", "ativo": "PEREGRINO", "nome": "Peregrino C", "curto": "P-C"},
    {"cod": "BRAVO", "ativo": "TBMT", "nome": "FPSO Bravo", "curto": "BRAVO"},
    {"cod": "POLVO_A", "ativo": "TBMT", "nome": "Polvo A", "curto": "POLVO A"},
]

# Atividade de Parada Programada (TA): área "TA - ..." ou "TA" como termo isolado no nome
# (ex.: "[TA] ...", "#TA ...", "TA: ...", "PÓS TA - ...").
RE_TA_NOME = re.compile(r"(?<![A-Za-zÀ-ÿ])TA(?![A-Za-zÀ-ÿ])")


def limpar_texto(valor):
    if pd.isna(valor):
        return ""
    texto = re.sub(r"\s+", " ", str(valor)).strip()
    if len(texto) >= 2 and texto[0] == texto[-1] and texto[0] in "\"'":
        texto = texto[1:-1].strip()
    return texto


def mapear_ativo(nome_ativo):
    chave = limpar_texto(nome_ativo).upper()
    for palavra, destino in MAPA_ATIVOS:
        if palavra in chave:
            return destino
    raise ValueError(f"Ativo não mapeado: {nome_ativo!r}")


def numero(valor):
    return 0.0 if pd.isna(valor) else float(valor)


def construir_registros(df):
    df = df.copy()
    df["_status"] = df["Status"].map(lambda s: limpar_texto(s).lower())
    total_planilha = len(df)
    df = df[df["_status"].isin(STATUS_ACEITOS)]

    contagem_ids = {}
    registros = []
    for _, linha in df.iterrows():
        ativo, unidade = mapear_ativo(linha["Ativo"])
        nome = limpar_texto(linha["Nome"])
        area = limpar_texto(linha["Área Requisitante"]) or "Sem coordenação"

        base_id = "|".join(
            [limpar_texto(linha["Ativo"]), nome, limpar_texto(linha["Equipamento"]),
             limpar_texto(linha["Ordem de Serviço"])]
        )
        ordem = contagem_ids.get(base_id, 0)
        contagem_ids[base_id] = ordem + 1
        id_escopo = hashlib.sha1(f"{base_id}|{ordem}".encode("utf-8")).hexdigest()[:10]

        qtd, dur, cs, cm = [], [], [], []
        for mes in MESES:
            qtd.append(round(numero(linha[f"POB Qtd {mes}"]), 2))
            dur.append(round(numero(linha[f"POB Duração {mes}"]), 2))
            cs.append(round(numero(linha[f"Custo de Serviço {mes}"]), 2))
            cm.append(round(numero(linha[f"Custo de Material {mes}"]), 2))

        registros.append({
            "id": id_escopo,
            "a": ativo,
            "u": unidade,
            "n": nome,
            "ar": area,
            "st": STATUS_ACEITOS[linha["_status"]],
            "al": limpar_texto(linha["Alocação de Custo"]) or "—",
            "ct": limpar_texto(linha["Categoria"]) or "—",
            "ta": bool(area.upper().startswith("TA") or RE_TA_NOME.search(nome)),
            "q": qtd, "d": dur, "cs": cs, "cm": cm,
        })
    return registros, total_planilha


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("planilha", help="Caminho do .xlsx exportado (aba 'Data')")
    ap.add_argument("-o", "--saida", default=str(SAIDA_PADRAO), help="HTML de saída")
    ap.add_argument("--top-por-ativo", type=int, default=0, metavar="N",
                    help="pré-marca os N escopos de maior custo de cada ativo")
    args = ap.parse_args()

    df = pd.read_excel(args.planilha, sheet_name="Data")
    registros, total_planilha = construir_registros(df)

    selecao = []
    if args.top_por_ativo > 0:
        for ativo in ATIVOS:
            do_ativo = [r for r in registros if r["a"] == ativo["cod"]]
            do_ativo.sort(key=lambda r: -(sum(r["cs"]) + sum(r["cm"])))
            selecao += do_ativo[: args.top_por_ativo]

    dados = {
        "meta": {
            "fonte": Path(args.planilha).name,
            "gerado_em": datetime.now().strftime("%d/%m/%Y"),
            "ano": 2027,
            "total_planilha": total_planilha,
            "total_considerados": len(registros),
        },
        "ativos": ATIVOS,
        "unidades": UNIDADES,
        "escopos": registros,
        "selecao_inicial": [r["id"] for r in selecao],
    }
    payload = json.dumps(dados, ensure_ascii=False, separators=(",", ":"))
    payload = payload.replace("</", "<\\/")  # nunca fechar o <script> por acidente

    html = TEMPLATE.read_text(encoding="utf-8")
    marcador = "/*__DADOS__*/null"
    if marcador not in html:
        sys.exit(f"Marcador {marcador!r} não encontrado no template.")
    Path(args.saida).write_text(html.replace(marcador, payload), encoding="utf-8")
    if selecao:
        arq = Path(args.saida).with_name(f"selecao_top{args.top_por_ativo}_por_ativo.json")
        nomes_ativos = {a["cod"]: a["nome"] for a in ATIVOS}
        nomes_unid = {u["cod"]: u["nome"] for u in UNIDADES}
        arq.write_text(json.dumps({
            "versao": 1, "fonte": Path(args.planilha).name,
            "marcados": [{"id": r["id"], "ativo": nomes_ativos[r["a"]], "unidade": nomes_unid[r["u"]],
                          "coordenacao": r["ar"], "escopo": r["n"]} for r in selecao],
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{len(selecao)} escopos pré-marcados -> {arq}")
    print(f"{len(registros)} escopos (de {total_planilha} na planilha) -> {args.saida}")


if __name__ == "__main__":
    main()
