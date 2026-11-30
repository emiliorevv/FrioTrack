import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { atenderIncidente, ErrorApi, obtenerIncidentes } from '../api/client'
import type { Incidente } from '../types'
import { Incidentes } from './Incidentes'

vi.mock('../api/client', async (importOriginal) => {
  const original = await importOriginal<typeof import('../api/client')>()
  return {
    ...original,
    obtenerIncidentes: vi.fn(),
    atenderIncidente: vi.fn(),
  }
})

const TS = '2026-12-02T19:05:00+00:00'

function incidente(cambios: Partial<Incidente> = {}): Incidente {
  return {
    id: 4,
    playbook: 'respuesta-incidente-v1',
    estado: 'abierto',
    abierto_en: TS,
    cerrado_en: null,
    cerrado_por: null,
    alerta: {
      id: 7,
      regla_id: '3b8e2f6a-9c41-4d7e-8a15-2f6c0d9e7b41',
      regla: 'Fuerza bruta de credenciales en la API',
      severidad: 'high',
      ts: TS,
      ip_origen: '203.0.113.66',
      detalle: {},
      accion: 'bloquear_ip',
    },
    pasos: [
      {
        orden: 1,
        paso: 'contener',
        estado: 'ok',
        detalle: 'IP 203.0.113.66 bloqueada 60 min en la API',
        ts: TS,
      },
      {
        orden: 2,
        paso: 'evidencia',
        estado: 'ok',
        detalle: '12 intentos fallidos en 300 s',
        ts: TS,
      },
      {
        orden: 3,
        paso: 'notificar',
        estado: 'ok',
        detalle: 'Aviso en el panel SIEM',
        ts: TS,
      },
      {
        orden: 4,
        paso: 'atencion',
        estado: 'pendiente',
        detalle: 'Esperando',
        ts: null,
      },
      {
        orden: 5,
        paso: 'cierre',
        estado: 'pendiente',
        detalle: 'Se cierra al atenderlo',
        ts: null,
      },
    ],
    ...cambios,
  }
}

describe('Incidentes', () => {
  beforeEach(() => {
    vi.mocked(obtenerIncidentes).mockReset()
    vi.mocked(atenderIncidente).mockReset()
  })

  it('muestra el incidente con los 5 pasos del playbook', async () => {
    vi.mocked(obtenerIncidentes).mockResolvedValue([incidente()])

    render(<Incidentes puedeAtender />)

    expect(
      await screen.findByText('Fuerza bruta de credenciales en la API'),
    ).toBeInTheDocument()
    expect(screen.getByText('1 abierto')).toBeInTheDocument()
    const pasos = screen.getByRole('list', { name: 'Pasos del playbook' })
    expect(pasos.querySelectorAll('li')).toHaveLength(5)
    expect(
      screen.getByText('IP 203.0.113.66 bloqueada 60 min en la API'),
    ).toBeInTheDocument()
    expect(screen.getAllByText('Pendiente')).toHaveLength(2)
  })

  it('atiende y cierra el incidente', async () => {
    vi.mocked(obtenerIncidentes).mockResolvedValue([incidente()])
    vi.mocked(atenderIncidente).mockResolvedValue(
      incidente({
        estado: 'cerrado',
        cerrado_por: 'jefe',
        pasos: incidente().pasos.map((paso) => ({ ...paso, estado: 'ok' })),
      }),
    )

    render(<Incidentes puedeAtender />)
    fireEvent.click(
      await screen.findByRole('button', { name: 'Atender y cerrar' }),
    )

    await waitFor(() => expect(screen.getByText('Cerrado')).toBeInTheDocument())
    expect(atenderIncidente).toHaveBeenCalledWith(4)
    expect(screen.getByText(/Cerrado por jefe/)).toBeInTheDocument()
    expect(
      screen.queryByRole('button', { name: 'Atender y cerrar' }),
    ).toBeNull()
  })

  it('el gerente no ve el botón de atender', async () => {
    vi.mocked(obtenerIncidentes).mockResolvedValue([incidente()])

    render(<Incidentes puedeAtender={false} />)

    await screen.findByText('Fuerza bruta de credenciales en la API')
    expect(
      screen.queryByRole('button', { name: 'Atender y cerrar' }),
    ).toBeNull()
  })

  it('un 409 refresca la lista en vez de mostrar error', async () => {
    vi.mocked(obtenerIncidentes)
      .mockResolvedValueOnce([incidente()])
      .mockResolvedValue([incidente({ estado: 'cerrado' })])
    vi.mocked(atenderIncidente).mockRejectedValue(
      new ErrorApi('El incidente ya está cerrado', 409),
    )

    render(<Incidentes puedeAtender />)
    fireEvent.click(
      await screen.findByRole('button', { name: 'Atender y cerrar' }),
    )

    await waitFor(() => expect(screen.getByText('Cerrado')).toBeInTheDocument())
    expect(obtenerIncidentes).toHaveBeenCalledTimes(2)
  })

  it('muestra el mensaje vacío', async () => {
    vi.mocked(obtenerIncidentes).mockResolvedValue([])

    render(<Incidentes puedeAtender />)

    expect(await screen.findByText(/Sin incidentes/)).toBeInTheDocument()
  })
})
