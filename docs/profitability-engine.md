# Profitability engine

All values use Decimal. Send amounts as strings with at most two fractional digits and percentages as fractions. Each FX rate expresses reference units per original currency unit. Convert both price and shipping. An identity conversion is always one. Discovery takes the latest direct rate at or before calculation time within the same freshness window as offers. There is no inversion or triangulation.

## Defaults

EUR, minimum contribution 25, minimum margin 0.30, maximum landed cost 300, maximum age 48 hours. Shipping costs 2.20 per started kilogram in addition to the quoted domestic shipping and optional flat international charge. Packaging costs 1 and advertising costs 4 per sale. Returns reserve and discount are each 0.05. Commission, processing and flat international charges start at zero. Set these to actual costs before comparing markets. Changing reference currency requires restating all monetary assumptions.

## VAT scenarios

Gross mode takes purchase and sale prices as cash amounts. Both VAT adjustments must be zero. Recoverable mode assumes a VAT-inclusive purchase with fully recoverable product input VAT and a VAT-inclusive selling price. Set input_vat explicitly above zero and output_vat to the applicable modeled rate. Zero output VAT means no output deduction. Shipping and other expenses are already effective costs. No further VAT adjustment applies to them. Fee percentages and reserve apply to gross customer receipts. These are scenario assumptions with no jurisdiction, registration, invoicing or tax liability determination.

## Calculation

Let P be converted purchase price, H converted domestic shipping plus flat international freight plus per_kg times ceiling(weight_kg), and F packaging plus advertising plus payment_fixed plus last_mile_shipping. Let i and o be input and output VAT rates.

```text
S = round_cent((destination price + destination shipping) × destination FX × (1 − discount))
R = S / (1 + o)
L = P / (1 + i) + H
k = 1 / (1 + o) − commission − payment_rate − returns
profit = S × k − F − L
margin = profit / R
ROI = profit / L
break_even = ceil_cent((L + F) / k)
cap = min(max_investment, S × k − F − max(min_profit, min_margin × R))
max_purchase = floor_cent((cap − H) × (1 + i))
eligible = L ≤ cap
```

S is the delivered gross selling price. R is revenue, L is landed cost and profit is estimated net contribution before overhead and income taxes. last_mile_shipping defaults to zero. Set it to the seller’s effective outbound delivery cost in reference currency. It reduces contribution and maximum purchase and raises break-even, while landed cost remains unchanged. Destination shipping is part of the competitor’s delivered price. Max purchase is the gross product-only amount in reference currency. Null indicates no positive cent amount qualifies. Reject nonpositive retention or rounded sale. Thresholds include equality, tested before display rounding with VAT denominators cleared. Round money half up and ratios to six decimals, except the conservative break-even and cap rounding above.

For a €50 purchase, €100 competing price, 1 kg and zero quoted shipping, defaults yield €95 sale, €52.20 landed, €33.05 contribution, 34.7895% margin, 63.3142% ROI, €60.22 break-even and €54.55 maximum purchase.
