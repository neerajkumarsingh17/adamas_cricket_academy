import { Fragment, useMemo, useState } from 'react'
import { ApiError } from '../../../api/client'
import { AsyncBoundary, DefaultEmptyState, RowSkeleton } from '../../../components/AsyncBoundary'
import { inputClass } from '../../../components/Field'
import { PageHeader } from '../../../components/PageHeader'
import type { MatrixGrant, PermissionMatrix } from '../api/roles'
import { usePermissionMatrix, useToggleGrant } from '../hooks/usePermissionMatrix'

// Roles & Permissions — docs/03-rbac.md. Users get actions through the
// roles assigned to them; this grid decides what each role can do. A tick
// is "can do this"; "Own" means only on the role's own records (a parent
// on their own child, a student on themselves). The server decides every
// rule shown here (who may edit, which cells are locked) — the UI only
// mirrors it. Only the last role able to manage this screen is ever
// locked, so it can't be left with nobody to manage it.

const cellKey = (role: string, permission: string) => `${role}:${permission}`

function Legend() {
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-gray-600">
      <span className="flex items-center gap-1.5">
        <CellFace state="all" /> Allowed
      </span>
      <span className="flex items-center gap-1.5">
        <CellFace state="own" /> Own records only
      </span>
      <span className="flex items-center gap-1.5">
        <CellFace state="none" /> Not allowed
      </span>
      <span className="flex items-center gap-1.5">
        <CellFace state="all" locked /> Locked — last role that can manage permissions
      </span>
    </div>
  )
}

type CellState = 'all' | 'own' | 'none'

function CellFace({ state, locked = false }: { state: CellState; locked?: boolean }) {
  const base =
    'inline-flex h-7 w-7 items-center justify-center rounded-md border text-xs font-semibold'
  if (state === 'none') {
    return <span className={`${base} border-gray-300 bg-white text-gray-400`}>–</span>
  }
  if (locked) {
    return (
      <span className={`${base} border-gray-300 bg-gray-100 text-gray-500`}>
        {state === 'own' ? 'Own' : '✓'}
      </span>
    )
  }
  return (
    <span
      className={`${base} border-green-600 bg-green-50 text-green-700 ${
        state === 'own' ? 'w-auto px-1.5 text-[11px]' : ''
      }`}
    >
      {state === 'own' ? 'Own' : '✓'}
    </span>
  )
}

function Matrix({
  data,
  search,
  onError,
}: {
  data: PermissionMatrix
  search: string
  onError: (message: string) => void
}) {
  const toggle = useToggleGrant()

  const grants = useMemo(() => {
    const map = new Map<string, MatrixGrant>()
    for (const g of data.grants) map.set(cellKey(g.role, g.permission), g)
    return map
  }, [data.grants])

  const locked = useMemo(
    () => new Set(data.locked.map((c) => cellKey(c.role, c.permission))),
    [data.locked],
  )

  const term = search.trim().toLowerCase()
  const modules = data.modules
    .map((m) => ({
      ...m,
      permissions: m.name.toLowerCase().includes(term)
        ? m.permissions
        : m.permissions.filter(
            (p) => p.verb_label.toLowerCase().includes(term) || p.code.includes(term),
          ),
    }))
    .filter((m) => m.permissions.length > 0)

  if (modules.length === 0) {
    return <DefaultEmptyState message="No module or action matches your search." />
  }

  function onCell(role: PermissionMatrix['roles'][number], permissionId: string, label: string) {
    const existing = grants.get(cellKey(role.id, permissionId))
    const run = existing
      ? toggle.mutateAsync({ kind: 'revoke', grant: existing })
      : toggle.mutateAsync({
          kind: 'grant',
          role: role.id,
          permission: permissionId,
        })
    run.catch((error: unknown) =>
      onError(
        error instanceof ApiError
          ? error.message
          : `Couldn't update ${role.name} · ${label}. Please try again.`,
      ),
    )
  }

  return (
    <div className="overflow-auto rounded-lg border border-gray-200 bg-white shadow-sm max-h-[calc(100vh-16rem)]">
      <table className="min-w-full border-separate border-spacing-0 text-sm">
        <thead>
          <tr>
            <th
              scope="col"
              className="sticky left-0 top-0 z-30 min-w-[150px] sm:min-w-[220px] border-b border-r border-gray-200 bg-gray-50 px-4 py-3 text-left text-xs font-semibold uppercase tracking-wide text-gray-600"
            >
              Permission
            </th>
            {data.roles.map((role) => (
              <th
                key={role.id}
                scope="col"
                title={role.description || role.name}
                className="sticky top-0 z-20 w-[92px] min-w-[92px] border-b border-gray-200 bg-gray-50 px-2 py-3 text-center align-bottom text-xs font-semibold leading-tight text-gray-700"
              >
                {role.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {modules.map((module) => (
            <Fragment key={module.module}>
              <tr>
                <th
                  scope="rowgroup"
                  colSpan={data.roles.length + 1}
                  className="border-b border-gray-200 bg-brand-50 px-4 py-2 text-left text-xs font-semibold uppercase tracking-wide text-brand-700"
                >
                  <span className="sticky left-4">{module.name}</span>
                </th>
              </tr>
              {module.permissions.map((permission) => {
                const label = `${module.name} · ${permission.verb_label}`
                return (
                  <tr key={permission.id} className="group">
                    <th
                      scope="row"
                      className="sticky left-0 z-10 border-b border-r border-gray-100 bg-white px-3 py-2 text-left font-normal sm:px-4 group-hover:bg-gray-50"
                    >
                      <div className="text-sm font-medium text-gray-900">
                        {permission.verb_label}
                      </div>
                      <div className="font-mono text-xs text-gray-500">{permission.code}</div>
                    </th>
                    {data.roles.map((role) => {
                      const grant = grants.get(cellKey(role.id, permission.id))
                      const state: CellState = grant ? (grant.scope as CellState) : 'none'
                      const isLocked = locked.has(cellKey(role.id, permission.id))
                      const allowed = grant ? data.can_edit : data.can_add
                      const disabled = isLocked || !allowed
                      const pending = grant?.id.startsWith('pending-') ?? false
                      return (
                        <td
                          key={role.id}
                          className="border-b border-gray-100 px-2 py-2 text-center group-hover:bg-gray-50"
                        >
                          <button
                            type="button"
                            aria-pressed={state !== 'none'}
                            aria-label={`${role.name}: ${label}${
                              state === 'own' ? ' (own records only)' : ''
                            }`}
                            title={
                              isLocked
                                ? `Locked — ${role.name} is the last role that can manage roles & permissions. Give it to another role first.`
                                : `${role.name} · ${label}`
                            }
                            disabled={disabled || pending}
                            onClick={() => onCell(role, permission.id, label)}
                            className="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-500 focus-visible:ring-offset-1 enabled:hover:opacity-80 disabled:cursor-not-allowed"
                          >
                            <CellFace state={state} locked={isLocked} />
                          </button>
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function RolesPermissionsPage() {
  const query = usePermissionMatrix()
  const [search, setSearch] = useState('')
  const [error, setError] = useState<string | null>(null)
  const readOnly = query.data ? !query.data.can_add && !query.data.can_edit : false

  return (
    <div className="px-4 py-8">
      <div className="mx-auto min-w-0 max-w-7xl">
        <PageHeader
          title="Roles & permissions"
          subtitle="What each role can do. A user gets every action of the roles assigned to them."
          motif="ground"
        />

        <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <input
            type="search"
            className={`${inputClass} sm:w-72`}
            placeholder="Search module or action"
            aria-label="Search module or action"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <Legend />
        </div>

        {readOnly && (
          <p className="mb-4 rounded-md border border-blue-200 bg-blue-50 px-4 py-2 text-sm text-blue-800">
            You can view this matrix but not change it.
          </p>
        )}

        {error && (
          <div
            role="alert"
            className="mb-4 flex items-start justify-between gap-3 rounded-md border border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700"
          >
            <span>{error}</span>
            <button
              type="button"
              className="text-red-700 hover:underline"
              onClick={() => setError(null)}
            >
              Dismiss
            </button>
          </div>
        )}

        <AsyncBoundary
          isPending={query.isPending}
          isError={query.isError}
          error={query.error}
          data={query.data}
          onRetry={() => void query.refetch()}
          skeleton={<RowSkeleton rows={10} />}
          isEmpty={(d) => d.roles.length === 0 || d.modules.length === 0}
          empty={<DefaultEmptyState message="No roles or permissions are set up yet." />}
        >
          {(data) => <Matrix data={data} search={search} onError={setError} />}
        </AsyncBoundary>
      </div>
    </div>
  )
}
