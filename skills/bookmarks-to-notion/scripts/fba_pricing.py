#!/usr/bin/env python3
"""Compute per-unit FBA head freight and estimate a purchase-cost limit."""

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP, localcontext
from math import prod


CENT = Decimal("0.01")
VOLUME_DIVISOR = Decimal(6000)


def decimal_number(value: str) -> Decimal:
    try:
        number = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("expected a finite number") from exc
    if not number.is_finite():
        raise argparse.ArgumentTypeError("expected a finite number")
    return number


def freight_quote(dimensions_cm, gross_kg, rates):
    """Keep dimensional weight unrounded until calculating the cash amounts."""
    if any(side <= 0 for side in dimensions_cm) or gross_kg <= 0:
        raise ValueError("package dimensions and gross weight must be positive")
    if any(rate < 0 for rate in rates):
        raise ValueError("freight rates must be nonnegative")
    with localcontext() as context:
        context.prec = 40
        volume_cm3 = prod(dimensions_cm)
        billable_volume = max(gross_kg * VOLUME_DIVISOR, volume_cm3)
        ocean, air = [
            (billable_volume * rate / VOLUME_DIVISOR).quantize(CENT, rounding=ROUND_HALF_UP)
            for rate in rates
        ]
        return {
            "dimensional_kg": str(volume_cm3 / VOLUME_DIVISOR),
            "billable_kg": str(billable_volume / VOLUME_DIVISOR),
            "ocean_cny": str(ocean),
            "air_cny": str(air),
        }


def cost_limit(net_at_zero, revenue, target_percent):
    """Use displayed CNY values from the selected season to seed a web recheck."""
    if revenue <= 0 or not 0 <= target_percent < 100:
        raise ValueError("revenue must be positive and target percent must be in [0, 100)")
    budget = net_at_zero - revenue * target_percent / Decimal(100)
    if budget < 0:
        return {"max_purchase_cost_cny": None}
    return {"max_purchase_cost_cny": str(budget.quantize(CENT, rounding=ROUND_FLOOR))}


def batch_quotes(rows):
    """Run independent local calculations without losing the card/route association."""
    if not isinstance(rows, list):
        raise ValueError("expected an array of quotes")
    results = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key in results:
            raise ValueError("each quote needs a unique non-empty string id")
        try:
            if row["command"] == "freight":
                dimensions = row["dimensions_cm"]
                rates = row["rates"]
                if not isinstance(dimensions, list) or len(dimensions) != 3:
                    raise ValueError("expected three dimensions")
                if not isinstance(rates, list) or len(rates) != 2:
                    raise ValueError("expected ocean and air rates")
                results[key] = freight_quote(
                    [decimal_number(str(side)) for side in dimensions],
                    decimal_number(str(row["gross_kg"])),
                    [decimal_number(str(rate)) for rate in rates],
                )
            elif row["command"] == "cost-limit":
                results[key] = cost_limit(
                    decimal_number(str(row["net_at_zero_cny"])),
                    decimal_number(str(row["revenue_cny"])),
                    decimal_number(str(row["target_percent"])),
                )
            else:
                raise ValueError("expected freight or cost-limit")
        except (KeyError, ValueError, InvalidOperation, argparse.ArgumentTypeError) as exc:
            results[key] = {"error": str(exc)}
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("batch", help="Read tagged freight or cost-limit requests from JSON stdin.")
    freight = commands.add_parser("freight")
    freight.add_argument("--dimensions-cm", type=decimal_number, nargs=3, required=True)
    freight.add_argument("--gross-kg", type=decimal_number, required=True)
    freight.add_argument("--rates", type=decimal_number, nargs=2, metavar=("OCEAN", "AIR"), required=True)
    limit = commands.add_parser("cost-limit")
    limit.add_argument("--net-at-zero-cny", type=decimal_number, required=True)
    limit.add_argument("--revenue-cny", type=decimal_number, required=True)
    limit.add_argument("--target-percent", type=decimal_number, required=True)
    args = parser.parse_args()

    try:
        if args.command == "batch":
            result = batch_quotes(json.loads(sys.stdin.buffer.read()))
        elif args.command == "freight":
            result = freight_quote(args.dimensions_cm, args.gross_kg, args.rates)
        else:
            result = cost_limit(args.net_at_zero_cny, args.revenue_cny, args.target_percent)
    except (ValueError, InvalidOperation) as exc:
        parser.error(str(exc))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
