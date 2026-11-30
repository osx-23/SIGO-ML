from datetime import date
import pytest
from pydantic import ValidationError
from app.api.inventory import ForecastRequest, Series, forecast

def series(values):
    return Series(productoId=1, historial=[
        {"periodo": date(2026, i+1, 1), "consumo": v}
        for i,v in enumerate(values)])

def test_missing_month_not_zero():
    s = series([10,20,30])
    assert forecast(s,date(2026,5,1),date(2026,5,1))["modelo"] == "SIN_DATOS"

def test_baseline_and_recursive_forecast():
    r = forecast(series([10,20,30]), date(2026,4,1), date(2026,5,1))
    assert r["consumoActual"] == 20
    assert r["consumoProyectado"] == 23.33
    assert r["mae"] is None

def test_validation_no_future_leakage():
    with pytest.raises(ValidationError):
        ForecastRequest(corte=date(2026,3,1), periodo=date(2026,3,1), series=[series([1,2,3])])

def test_model_comparison():
    r = forecast(series([20]*8), date(2026,9,1), date(2026,9,1))
    assert r["modelo"] == "PROMEDIO_MOVIL"
    assert r["mae"] == 0
    assert r["mesesEvaluacion"] == 2
