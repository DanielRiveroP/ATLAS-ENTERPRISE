"""Scenario arithmetic from declared inputs, with unknowns kept as null."""

from decimal import Decimal, InvalidOperation, ROUND_CEILING

MONEY = ("unit_revenue", "unit_cost", "monthly_fixed", "upfront")
UNITS = ("validation_units", "scale_units")


def scenarios(label: str, inputs: dict | None = None) -> dict:
    inputs = {} if inputs is None else inputs
    unknown_keys = inputs.keys() - {*MONEY, *UNITS, "basis"}
    if unknown_keys:
        raise ValueError(f"Supuesto sin reconocer: {', '.join(sorted(unknown_keys))}.")
    basis = inputs.get("basis")
    if inputs and (not isinstance(basis, str) or not basis.strip() or len(basis) > 400):
        raise ValueError("Indica en basis de dónde salen los supuestos y qué costes incluyen.")
    money = {}
    for key in MONEY:
        raw = inputs.get(key)
        if raw is None:
            money[key] = None
            continue
        if type(raw) not in {str, int, float} or len(str(raw)) > 30:
            raise ValueError(f"Importe inválido para {key}.")
        try:
            value = Decimal(str(raw))
        except InvalidOperation as exc:
            raise ValueError(f"Importe inválido para {key}.") from exc
        if not value.is_finite() or not 0 <= value <= 100_000_000 or value.as_tuple().exponent < -4:
            raise ValueError(f"{key} debe ser un importe no negativo con hasta cuatro decimales.")
        money[key] = value
    units = {key: inputs.get(key) for key in UNITS}
    for key, quantity in units.items():
        if quantity is not None and (type(quantity) is not int or not 0 <= quantity <= 100_000_000):
            raise ValueError(f"{key} debe ser un número entero de unidades no negativo.")
    if all(value is not None for value in units.values()) and units["scale_units"] < units["validation_units"]:
        raise ValueError("Las unidades de escala deben ser al menos las de validación.")

    def amount(quantity, unit):
        if quantity == 0:
            return Decimal(0)
        return quantity * unit if quantity is not None and unit is not None else None

    def write(value):
        return str(value.quantize(Decimal("0.01"))) if value is not None else None

    rows = []
    for name, quantity in (("sin_ventas", 0), ("validacion", units["validation_units"]),
                           ("escala", units["scale_units"])):
        revenue = amount(quantity, money["unit_revenue"])
        variable = amount(quantity, money["unit_cost"])
        fixed, upfront = money["monthly_fixed"], money["upfront"]
        operating = revenue - variable - fixed if all(
            value is not None for value in (revenue, variable, fixed)
        ) else None
        first_month = operating - upfront if operating is not None and upfront is not None else None
        rows.append({"name": name, "units_month": quantity, "revenue_eur": write(revenue),
                     "variable_eur": write(variable), "operating_eur": write(operating),
                     "first_month_eur": write(first_month)})

    contribution = (money["unit_revenue"] - money["unit_cost"]
                    if all(money[key] is not None for key in ("unit_revenue", "unit_cost")) else None)
    fixed = money["monthly_fixed"]
    breakeven = (int((fixed / contribution).to_integral_value(rounding=ROUND_CEILING))
                 if fixed is not None and contribution is not None and contribution > 0 else None)
    return {
        "currency": "EUR",
        "unit": label,
        "input_status": "supuestos_del_propietario" if inputs else "datos_economicos_no_medidos",
        "basis": basis,
        "inputs": {key: format(value, "f") if value is not None else None for key, value in money.items()} | units,
        "formulas": {
            "revenue_eur": "unidades × ingreso efectivo por unidad",
            "operating_eur": "ingreso − unidades × coste variable unitario − costes fijos mensuales",
            "first_month_eur": "margen operativo − inversión inicial",
        },
        "monthly_break_even_units": breakeven,
        "scenarios": rows,
        "limitations": "Escenarios condicionales. Incorpora comisiones, impuestos, devoluciones y horas si aplican.",
    }
