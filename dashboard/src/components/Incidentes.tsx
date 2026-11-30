import { useEffect, useState } from 'react'
import { atenderIncidente, ErrorApi, obtenerIncidentes } from '../api/client'
import type { Incidente, PasoIncidente } from '../types'
import { TiempoRelativo } from './TiempoRelativo'

/** Cada cuánto se vuelve a pedir la lista; el detector corre cada minuto. */
export const INTERVALO_INCIDENTES_MS = 10_000

const ETIQUETA_PASO: Record<string, string> = {
  contener: 'Contener',
  evidencia: 'Evidencia',
  notificar: 'Notificar',
  atencion: 'Atención',
  cierre: 'Cierre',
}

const ETIQUETA_ESTADO_PASO: Record<string, string> = {
  ok: 'Hecho',
  pendiente: 'Pendiente',
  fallido: 'Falló',
}

function etiquetaPaso(paso: PasoIncidente): string {
  return ETIQUETA_PASO[paso.paso] ?? paso.paso
}

function etiquetaEstadoPaso(estado: string): string {
  return ETIQUETA_ESTADO_PASO[estado] ?? estado
}

function tonoPaso(estado: string): 'ok' | 'warn' | 'danger' {
  if (estado === 'ok') return 'ok'
  if (estado === 'fallido') return 'danger'
  return 'warn'
}

interface IncidentesProps {
  /** `dueno` y `jefe_cocina` pueden atender; `gerente` solo consulta. */
  puedeAtender: boolean
}

/**
 * Incidentes del playbook SOAR (ADR-0013): cada alerta del detector abre uno
 * con su línea de tiempo. Tiene su propio polling para no tocar los carriles
 * de `useDashboard`.
 */
export function Incidentes({ puedeAtender }: IncidentesProps) {
  const [incidentes, setIncidentes] = useState<Incidente[]>([])
  const [cargado, setCargado] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [atendiendo, setAtendiendo] = useState<number | null>(null)

  // Subir la versión fuerza una recarga inmediata (por ejemplo, tras un 409).
  const [version, setVersion] = useState(0)

  useEffect(() => {
    let controlador: AbortController | null = null

    const cargar = () => {
      controlador?.abort()
      const actual = new AbortController()
      controlador = actual
      obtenerIncidentes(actual.signal)
        .then((lista) => {
          if (actual.signal.aborted) return
          setIncidentes(lista)
          setError(null)
        })
        .catch((causa: unknown) => {
          if (actual.signal.aborted) return
          setError(causa instanceof Error ? causa.message : 'Error desconocido')
        })
        .finally(() => {
          if (!actual.signal.aborted) setCargado(true)
        })
    }

    cargar()
    const timer = window.setInterval(cargar, INTERVALO_INCIDENTES_MS)
    return () => {
      window.clearInterval(timer)
      controlador?.abort()
    }
  }, [version])

  const atender = async (id: number) => {
    setAtendiendo(id)
    try {
      const actualizado = await atenderIncidente(id)
      setIncidentes((actuales) =>
        actuales.map((fila) => (fila.id === id ? actualizado : fila)),
      )
      setError(null)
    } catch (causa) {
      // 409: alguien más ya lo cerró; se refresca en vez de mostrar error.
      if (causa instanceof ErrorApi && causa.status === 409) {
        setVersion((valor) => valor + 1)
      } else {
        setError(
          causa instanceof Error
            ? causa.message
            : 'No se pudo atender el incidente.',
        )
      }
    } finally {
      setAtendiendo(null)
    }
  }

  const abiertos = incidentes.filter((fila) => fila.estado === 'abierto').length
  const mensajeVacio = error
    ? 'No se pudieron cargar los incidentes.'
    : cargado
      ? 'Sin incidentes. Cuando el detector dispare una regla, el playbook abre uno aquí.'
      : 'Cargando incidentes…'

  return (
    <section className="incidentes" aria-labelledby="incidentes-title">
      <div className="section-heading">
        <div>
          <h2 id="incidentes-title">Respuesta a incidentes</h2>
          <p>Playbook SOAR: contención automática y línea de tiempo.</p>
        </div>
        <span className={`tag${abiertos > 0 ? ' tag--danger' : ''}`}>
          {abiertos > 0
            ? `${abiertos} abierto${abiertos === 1 ? '' : 's'}`
            : 'SOAR'}
        </span>
      </div>

      {error && incidentes.length > 0 && (
        <p className="security__aviso" role="status">
          {error}
        </p>
      )}

      {incidentes.length === 0 ? (
        <p className="security__empty">{mensajeVacio}</p>
      ) : (
        <ul className="incidentes__lista">
          {incidentes.map((incidente) => {
            const abierto = incidente.estado === 'abierto'
            return (
              <li className="incidentes__item" key={incidente.id}>
                <div className="incidentes__cabecera">
                  <p className="security__title">
                    {incidente.alerta.regla}
                    <span
                      className={`tag ${abierto ? 'tag--danger' : 'tag--ok'}`}
                    >
                      {abierto ? 'Abierto' : 'Cerrado'}
                    </span>
                  </p>
                  <TiempoRelativo
                    className="security__time"
                    ts={incidente.abierto_en}
                  />
                </div>
                <p className="security__detail">
                  Incidente #{incidente.id} ·{' '}
                  {incidente.alerta.ip_origen ?? 'Origen desconocido'}
                  {incidente.cerrado_por &&
                    ` · Cerrado por ${incidente.cerrado_por}`}
                </p>

                <ol
                  className="incidentes__pasos"
                  aria-label="Pasos del playbook"
                >
                  {incidente.pasos.map((paso) => (
                    <li
                      key={paso.orden}
                      className={`incidentes__paso incidentes__paso--${tonoPaso(paso.estado)}`}
                    >
                      <span className="incidentes__marca" aria-hidden="true" />
                      <div>
                        <p className="incidentes__paso-titulo">
                          {paso.orden}. {etiquetaPaso(paso)}{' '}
                          <span className="incidentes__paso-estado">
                            {etiquetaEstadoPaso(paso.estado)}
                          </span>
                        </p>
                        <p className="incidentes__paso-detalle">
                          {paso.detalle}
                        </p>
                      </div>
                    </li>
                  ))}
                </ol>

                {abierto && puedeAtender && (
                  <button
                    type="button"
                    className="retry-button retry-button--sm incidentes__atender"
                    disabled={atendiendo === incidente.id}
                    onClick={() => void atender(incidente.id)}
                  >
                    {atendiendo === incidente.id
                      ? 'Cerrando…'
                      : 'Atender y cerrar'}
                  </button>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
