"""Independent expected prices, transcribed from the 'Important examples from the supplied PDF' list in the
implementation brief (NOT from the seed generator), used to cross-check what was loaded into the database.
(db_treatment_name, expected_variant_text, price_pkr)"""

def _e(treatment, items):
    return [(treatment, v, p) for v, p in items]

EXPECTED = (
    _e("Laser Hair Removal", [("Face", 6000), ("Beard Line", 4500), ("Upper Lips", 1500), ("Chin", 3000), ("Neck", 4000), ("Chest", 6000),
        ("Half Arm", 6000), ("Full Arms", 8000), ("Under Arms", 4000), ("Belly", 6000), ("Bikini", 6000), ("Half Legs", 5000),
        ("Full Legs", 9000), ("Back", 8000), ("Toes", 2000), ("Full Body Female", 25000), ("Full Body Male", 30000)])
    + _e("Fillers", [("Lip", 35000), ("Chin", 35000), ("Cheek", 35000), ("Under Eye", 35000), ("Liquid Rhinoplasty", 45000)])
    + _e("Hydrafacial", [("Basic", 6000), ("Signature", 8000), ("Elite Hydra", 10000), ("Collagen Hydra", 10000), ("Oxygeno Hydra", 12000), ("Hydra + Nanoneedling", 15000)])
    + _e("Mono Threads", [("PDO Monothreads", 4000), ("PCL Monothreads", 6000)])
    + _e("Botox (Korean)", [("Forehead", 35000), ("Crow Feet", 6000), ("Bunny Lines", 5000), ("Nose", 10000), ("Lipstick Line", 5000), ("Masseter", 40000),
        ("Marionette", 20000), ("Upper Face", 35000), ("Lower Face", 45000), ("Lower Face / Neck", 50000), ("Under Arm", 25000), ("Palm", 25000), ("Sole", 25000)])
    + _e("HIFU", [("Face", 45000), ("Jawline", 30000), ("Face / Neck", 50000), ("Arms", 45000), ("Abdomen", 55000), ("Leg", 60000), ("Hump", 25000)])
    + _e("Lipolytic Injections", [("Double Chin", 15000), ("Hump", 30000), ("Arms", 40000), ("Love Handles", 40000), ("Legs", 60000), ("Belly", 60000)])
    + _e("Scarlet Laser", [("RF + Microneedling", 25000), ("RF + Subcision", 30000)])
    + _e("Microneedling", [("Hyaluronic Acid Serum", 6000), ("Collagen Serum", 6000), ("Acne Serum", 8000), ("Radiance Serum", 8000), ("Meso Serum", 8000), ("Glutathione Vit C Cocktail", 15000)])
    + _e("Long Threads", [("PCL COGS", 15000), ("PDO COGS", 12000)])
    + _e("PRP", [("PRP + Mesotherapy", 10000), ("PRP + Microneedling", 10000), ("PRP + Subcision", 15000), ("PRP + Mesotherapy + Microneedling", 14000)])
    + _e("Booster Filler", [("starting price", 50000), ("Jalupro", 90000), ("Profhilo", 90000)])
    + _e("Stem Cell", [("Stem Cell", 45000)])
    + _e("Chemical Peel", [("Acne Peel", 5000), ("Bien Peel", 15000), ("Under Arms Peel", 6000), ("Under Legs Peel", 5000), ("Melasma Peel", 5000), ("Glow Peel", 5000), ("Yellow Peel", 15000)])
    + _e("Melasma / Glow Cocktail", [("Basic", 20000), ("Classic", 25000), ("Advanced", 30000)])
    + _e("Pico Q Switch", [("Face", 8000), ("Face + Neck", 10000), ("Under Arm", 8000)])
    + _e("Carbon Laser", [("Full Face", 6000), ("Face + Neck", 8000), ("Hand", 8000), ("Feet", 8000)])
    + _e("PDRN", [("Standard", 25000), ("Premium", 35000), ("Gold", 45000)])
    + _e("Polynucleotide", [("1%", 35000), ("2%", 45000), ("Under Eye", 30000)])
    + _e("Glutathione Drip", [("Swiss", 10000), ("Multivitamins", 12000), ("Spanish", 15000), ("Korean", 20000), ("American", 25000), ("NAD", 15000)])
    + _e("Exosomes (Korean)", [("1 Billion", 35000), ("5 Billion", 75000), ("10 Billion", 95000), ("16 Billion", 120000), ("50 Billion", 150000)])
    + _e("Resilielle (American)", [("2.5 Billion", 100000), ("10 Billion", 200000), ("20 Billion", 300000), ("50 Billion", 400000)])
    + _e("Invitra (American)", [("5 Billion", 150000), ("10 Billion", 220000), ("40 Billion", 350000)])
    + _e("Exovex (American)", [("1 Billion", 90000), ("5 Billion", 175000), ("12 Billion", 275000)])
    + _e("Weight Loss Injections", [("starting price", 200000)])
    + _e("Hair Transplant", [("starting price", 100000)])
    + _e("Gouri - Liquid Face Lift", [("Gouri", 120000)])
    + _e("CO2 Fractional Laser", [("Face", 30000), ("Face and Neck", 40000), ("Hands", 30000), ("Feet", 30000)])
)

# Types the brief says must be described as starting / conditional prices
STARTING = {("Fillers", "Lip"), ("Booster Filler", "starting price"), ("Weight Loss Injections", "starting price"), ("Hair Transplant", "starting price")}
