"""Forecast estimated material consumption, using only closed monthly series."""
from datetime import date
from math import ceil
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, model_validator
from sklearn.linear_model import Ridge
import numpy as np
from app.core.security import require_internal_service

router = APIRouter(dependencies=[Depends(require_internal_service)])


def month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


class Point(BaseModel):
    periodo: date
    consumo: Annotated[float, Field(ge=0, le=1e12, allow_inf_nan=False)]


class Series(BaseModel):
    productoId: Annotated[int, Field(gt=0)]
    historial: list[Point] = Field(max_length=24)

    @model_validator(mode="after")
    def validate_months(self):
        months = [p.periodo for p in self.historial]
        if any(p.day != 1 for p in months) or len(set(months)) != len(months):
            raise ValueError("Los periodos deben ser meses únicos")
        return self


class ForecastRequest(BaseModel):
    corte: date
    periodo: date
    series: list[Series] = Field(max_length=500)

    @model_validator(mode="after")
    def validate_request(self):
        if self.corte.day != 1 or self.periodo.day != 1:
            raise ValueError("Use el primer día del mes")
        if month_index(self.periodo) - month_index(self.corte) not in (0, 1):
            raise ValueError("Solo se admite el mes actual o siguiente")
        if len({s.productoId for s in self.series}) != len(self.series):
            raise ValueError("Productos duplicados")
        if any(p.periodo >= self.corte for s in self.series for p in s.historial):
            raise ValueError("Solo se admiten meses cerrados")
        return self


def baseline(values):
    return float(np.mean(values[-3:]))


def ridge(values):
    scale = max(1., float(np.mean(values)))
    v = np.asarray(values, dtype=float) / scale
    x = np.array([v[i-3:i] for i in range(3, len(v))])
    y = v[3:]
    model = Ridge(alpha=1.).fit(x, y)
    return max(0., float(model.predict(v[-3:].reshape(1, -1))[0]) * scale)


def forecast(series: Series, cutoff: date, target: date):
    by_month = {month_index(p.periodo): p.consumo for p in series.historial}
    vals = []
    m = month_index(cutoff) - 1
    while m in by_month:
        vals.append(by_month[m])
        m -= 1
    vals.reverse()
    out = dict(productoId=series.productoId, mesesHistorico=len(vals),
               modelo="SIN_DATOS", consumoActual=None, consumoProyectado=None,
               mae=None, maeBaseline=None, mesesEvaluacion=0)
    if len(vals) < 3:
        return out
    fn = baseline
    out["modelo"] = "PROMEDIO_MOVIL"
    if len(vals) >= 8:
        # Rolling-origin validation: no observations from the test month enter training.
        indices = range(max(6, len(vals)-3), len(vals))
        errors = [abs(ridge(vals[:i])-vals[i]) for i in indices]
        ref = [abs(baseline(vals[:i])-vals[i]) for i in indices]
        ml_error, ref_error = float(np.mean(errors)), float(np.mean(ref))
        out.update(maeBaseline=round(ref_error, 2), mesesEvaluacion=len(errors))
        if ml_error < ref_error:
            fn = ridge
            out["modelo"] = "RIDGE"
            out["mae"] = round(ml_error, 2)
        else:
            out["mae"] = round(ref_error, 2)
    current = fn(vals)
    projected = current if target == cutoff else fn(vals + [current])
    out.update(consumoActual=round(current, 2), consumoProyectado=round(projected, 2))
    return out


@router.post("/internal/v1/inventario/predecir")
def predecir_inventario(request: ForecastRequest):
    return [forecast(s, request.corte, request.periodo) for s in request.series]
