import { request } from '../../../api/client'
import type { components } from '../../../api/types.gen'

export type PermissionMatrix = components['schemas']['PermissionMatrix']
export type MatrixGrant = PermissionMatrix['grants'][number]
export type RolePermission = components['schemas']['RolePermission']

export const rolesApi = {
  matrix: () => request<PermissionMatrix>('/iam/role-permissions/matrix/'),

  grant: (role: string, permission: string) =>
    request<RolePermission>('/iam/role-permissions/', {
      method: 'POST',
      body: JSON.stringify({ role, permission }),
    }),

  revoke: (grantId: string) =>
    request<void>(`/iam/role-permissions/${grantId}/`, { method: 'DELETE' }),
}
