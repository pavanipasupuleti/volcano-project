from pathlib import Path
import pandas as pd

base = Path("data/external/kubernetes-config-defects/extracted/FIGSHARE-2024-09-12/FIGSHARE/datasets")

categories = pd.read_excel(base / "Categories.xlsx", dtype=str).fillna("")
consequences = pd.read_excel(base / "Consequences.xlsx", dtype=str).fillna("")
fixes = pd.read_excel(base / "Fixes.xlsx", dtype=str).fillna("")

if not (len(categories) == len(consequences) == len(fixes) == 719):
    raise SystemExit("Row counts differ. Stopping without creating the dataset.")

for column in ["Link", "Title", "Pull Links"]:
    for name, frame in [("Consequences", consequences), ("Fixes", fixes)]:
        left = categories[column].astype(str).str.strip()
        right = frame[column].astype(str).str.strip()
        if not left.equals(right):
            raise SystemExit(f"Record alignment failed for {name}, column {column}.")

combined = categories.copy()
combined["Consequence"] = consequences["Consequence Category"]
combined["Fix"] = fixes["Fix Pattern Category"]
combined.insert(0, "Source Row", range(2, len(combined) + 2))

mask = combined["Defect Category"].astype(str).str.strip().str.casefold().eq("pod scheduling")
selected = combined.loc[mask].copy()

if len(selected) != 12:
    raise SystemExit(f"Expected 12 Pod Scheduling records; found {len(selected)}.")

output = Path("data/external/pod_scheduling_defects.csv")
output.parent.mkdir(parents=True, exist_ok=True)
if output.exists():
    raise SystemExit(f"{output} already exists. No changes made; inspect it first.")

selected.to_csv(output, index=False)

print("Original records:", len(combined))
print("Official Pod Scheduling records:", len(selected))
print("\nSelected defect titles:")
for _, row in selected.iterrows():
    print(f"[{row['Source Row']}] {row['Title']}")
print("\nSaved:", output)
print("\nOfficial category counts:")
print(combined["Defect Category"].str.strip().value_counts().to_string())
