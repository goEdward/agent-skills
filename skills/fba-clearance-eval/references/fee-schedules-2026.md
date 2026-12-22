# Amazon FBA 2026 Standard-Size Fee Schedules (Reference)

> Default scope: **Standard-size, non-clothing, non-dangerous-goods** inventory.
> All calculations must still be executed via `scripts/fba_clearance_eval.py`.

## 1. Monthly Base Storage Fees

Note: Small Standard and Large Standard share the **Standard** monthly storage rate card.

| Site | Category / Size Tier | Billing Unit | Off-Peak (Jan–Sep) | Peak (Oct–Dec) |
| :--- | :--- | :--- | :--- | :--- |
| **US** | Standard (incl. Apparel) | `USD / ft³ / mo` | `$0.78` | `$2.40` |
| **US** | Standard Dangerous Goods (Hazmat) | `USD / ft³ / mo` | `$0.99` | `$3.63` |
| **US** | Oversize / Bulky | `USD / ft³ / mo` | `$0.56` | `$1.40` |
| **US** | Oversize Dangerous Goods (Hazmat) | `USD / ft³ / mo` | `$0.78` | `$2.43` |
| **DE (EU)** | Standard (Non-Clothing) | `EUR / m³ / mo` | `€27.54` | `€52.20` |
| **DE (EU)** | Standard Clothing / Shoes / Bags | `EUR / m³ / mo` | `€19.99` | `€29.23` |
| **DE (EU)** | Standard Dangerous Goods (Hazmat) | `EUR / m³ / mo` | `€30.00` | `€50.51` |
| **DE (EU)** | Oversize | `EUR / m³ / mo` | `€21.78` | `€34.49` |
| **DE (EU)** | Oversize Dangerous Goods (Hazmat) | `EUR / m³ / mo` | `€27.50` | `€43.89` |
| **UK** | Standard (Non-Clothing) | `GBP / ft³ / mo` | `£0.76` | `£1.51` |
| **UK** | Standard Clothing / Shoes / Bags | `GBP / ft³ / mo` | `£0.62` | `£0.82` |
| **UK** | Standard Dangerous Goods (Hazmat) | `GBP / ft³ / mo` | `£0.74` | `£1.30` |
| **UK** | Oversize | `GBP / ft³ / mo` | `£0.55` | `£0.87` |
| **UK** | Oversize Dangerous Goods (Hazmat) | `GBP / ft³ / mo` | `£0.70` | `£1.11` |

## 2. Monthly Aged Inventory Surcharge (Evaluated on 15th)

Stacks on top of the monthly base storage fee (`max(volume_fee, min_per_unit)` when applicable):

| Age Bracket (Days) | US (`USD/ft³`) | DE (`EUR/m³`) | UK (`GBP/ft³`) |
| :--- | :--- | :--- | :--- |
| `0 – 180` | `$0.00` | `€0.00` | `£0.00` |
| `181 – 210` | `$0.50` | `€0.00` | `£0.00` |
| `211 – 240` | `$1.00` | `€0.00` | `£0.00` |
| `241 – 270` | `$1.50` | `€47.99` | `£1.18` |
| `271 – 300` | `$5.45` | `€125.16` | `£3.14` |
| `301 – 330` | `$5.70` | `€129.92` | `£3.26` |
| `331 – 365` | `$5.90` | `€135.98` | `£3.41` |
| `366 – 455` | `$6.90` (min `$0.30/unit`) | `€227.63` (min `€0.20/unit`) | `£5.71` (min `£0.20/unit`) |
| `456+` | `$7.90` (min `$0.35/unit`) | `€261.97` (min `€0.25/unit`) | `£6.14` (min `£0.25/unit`) |

## 3. Standard-Size Removal / Disposal / Liquidation Reference

- **US**: Removal or Disposal `$0.84` (≤0.5 lb), `$1.53` (≤1 lb), `$2.27` (≤2 lb), `$2.89 + $1.06/extra lb`. Liquidation processing `$0.25/$0.30/$0.35/$0.40+` + 15% referral fee.
- **DE**: Local Return `€0.50` (≤200g), `€0.79` (≤500g), `€1.80` (≤1kg), `€2.32 + €0.87/kg`. Disposal `€0.74 / €1.19 / €2.73 / €3.73+€1.41/kg`. Liquidation processing `€0.42 / €0.52 / €0.93 / €1.02+€0.53/kg` + 15% referral fee.
- **UK**: Local Return `£0.49` (≤200g), `£0.71` (≤500g), `£1.57` (≤1kg), `£2.03 + £0.80/kg`. Disposal `£0.74 / £1.15 / £2.28 / £2.73+£0.88/kg`.

## 4. Upcoming Policy Note

- Effective **February 1, 2027**, Amazon US plans to consolidate the separate aged inventory surcharge and storage utilization surcharge into a single age-based monthly storage table.

## 5. EU oversize exits and boundaries

Use [Amazon Europe 2026, pp. 17 and 19](https://m.media-amazon.com/images/G/02/sell/images/260114-FBA-Rate-Card-EN.pdf#page=19) and [Seller Central inventory age bands](https://sellercentral.amazon.de/gp/help/external/200684750). The first per-unit minimum in Germany starts on day 366. The higher minimum starts on day 456.

| Weight | DE return / disposal / liquidation (€) | UK return / disposal / liquidation (£) |
| --- | --- | --- |
| ≤500 g | 2.46 / 3.74 / 0.83 | 2.13 / 3.06 / 0.85 |
| >500 g to 1 kg | 4.80 / 7.67 / 1.67 | 4.10 / 6.56 / 1.73 |
| >1 to 2 kg | 6.15 / 10.66 / 2.51 | 5.27 / 9.68 / 2.59 |
| >2 to 5 kg | 8.55 / 14.59 / 4.19 | 7.33 / 12.26 / 4.32 |
| >5 kg | 10.49 + 0.86/kg / 15.23 + 1.55/kg / 5.02 + 0.52/kg | 10.49 + 0.80/kg / 16.06 + 0.88/kg / 5.18 + 0.52/kg |

[Removal and disposal](https://sellercentral.amazon.de/gp/help/external/200685050) use each started kg above the threshold. The German help table lists €3.73 for the standard disposal base above 1 kg, while the PDF lists €3.74. The calculator uses the help value. UK standard liquidation processing is £0.37 / £0.49 / £0.80 / £1.06 + £0.53 per extra kg. For liquidation the same rounding is an estimate. Add 15% of gross recovery separately.
