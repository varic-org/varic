import api from './axios'

export * from './skillTypes'
import type { Skill, SkillIn, SkillScope } from './skillTypes'

const BASE = '/api/agent/workflow/skills'

export const skillService = {
  /** The workspace's skills: named, or the one a project is in. */
  list: (scope: SkillScope): Promise<Skill[]> =>
    api.get(`${BASE}/`, { params: scope }).then(r => r.data as Skill[]),

  create: (payload: SkillIn): Promise<Skill> =>
    api.post(`${BASE}/`, payload).then(r => r.data as Skill),

  update: (skillId: number, payload: SkillIn): Promise<Skill> =>
    api.put(`${BASE}/${skillId}/`, payload).then(r => r.data as Skill),

  remove: (skillId: number): Promise<void> =>
    api.delete(`${BASE}/${skillId}/`).then(() => undefined),
}
