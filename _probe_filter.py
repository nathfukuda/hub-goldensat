"""Roda aplicar_filtros direto pra ver se mudanças de preset realmente mudam o resultado."""
import sys
sys.path.insert(0, r"C:\Users\nathalia.fukuda\Desktop\Projetos\Hub")

from data import page_data

print("=== JSL (custom) ===")
df = page_data.carregar_dados("jsl")
print(f"df cru: {len(df)} linhas, colunas date-like: {[c for c in df.columns if 'ora' in c.lower() or 'data' in c.lower()]}")
print(f"date_col padrao: 'Hora de início' presente? {'Hora de início' in df.columns}")

for preset in ["7d", "30d", "90d", "ytd"]:
    out = page_data.aplicar_filtros(df, preset, None, None, None, date_col="Hora de início", utc=False, placas=None)
    print(f"  preset={preset:>5} -> {len(out)} linhas")

print()
print("=== TAGS (specs) ===")
df = page_data.carregar_dados("tags")
if df is not None:
    print(f"df cru: {len(df)} linhas, colunas: {list(df.columns)[:8]}")
    for preset in ["7d", "30d", "90d", "ytd"]:
        out = page_data.aplicar_filtros(df, preset, None, None, None, date_col="Criado em", utc=True)
        print(f"  preset={preset:>5} -> {len(out)} linhas")
else:
    print("(sem dados — fonte não disponível)")
