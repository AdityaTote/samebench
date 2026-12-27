// A narrow, testable example of constructor injection. Add the other domains
// when wiring their first feature. The Axios adapter owns wire validation.
export interface Workspace {
  workspace_id: string
  title: string
  learning_objective: string | null
  custom_instructions: string | null
  created_at: string
  updated_at: string
}
export interface Page<T> { items: T[]; next_cursor: string | null }
export interface Identity { user_id: string; onboarding: boolean }
export interface Admission {
  session_id: string
  workspace_id: string
  budget_seconds: number
  status: string
  voice: { signaling_url: string; join_token: string; expires_in: number }
}
export interface DeskTransport {
  // Implement with a protected Axios instance and domain-specific decoders.
  workspaces(cursor: string | null, signal: AbortSignal): Promise<Page<Workspace>>
  createWorkspace(body: {title: string}, intent: string, signal: AbortSignal): Promise<Workspace>
  join(workspaceId: string, body: {initial_instruction?: string}, intent: string,
       signal: AbortSignal): Promise<Admission>
}
export interface LoginTransport {
  // Consume the token internally, expose only safe identity to the UI.
  restore(): Promise<Identity>
  signIn(email: string, password: string): Promise<Identity>
  logout(): Promise<void>
}
export interface PeerController {
  connect(grant: Admission, signal: AbortSignal): Promise<void>
  end(requestId: string): Promise<void>
  dispose(): void
}
export class AuthService {
  constructor(private readonly login: LoginTransport) {}
  restore() { return this.login.restore() }
  signIn(email: string, password: string) { return this.login.signIn(email, password) }
  logout() { return this.login.logout() }
}
export class WorkspaceService {
  constructor(private readonly desk: DeskTransport) {}
  list(cursor: string | null, signal: AbortSignal) {
    return this.desk.workspaces(cursor, signal)
  }
  create(title: string, intent: string, signal: AbortSignal) {
    return this.desk.createWorkspace({title}, intent, signal)
  }
}
export class VoiceService {
  constructor(private readonly desk: DeskTransport, private readonly peer: PeerController) {}
  async join(id: string, instruction: string, intent: string, signal: AbortSignal) {
    const body = instruction.trim() ? {initial_instruction: instruction.trim()} : {}
    const grant = await this.desk.join(id, body, intent, signal)
    // Retain the session identity in the controller even if signaling fails.
    // Recovery uses /sessions/{id}/join-token, never a fresh Join on mount.
    await this.peer.connect(grant, signal)
    return {sessionId: grant.session_id}
  }
  end(requestId: string) { return this.peer.end(requestId) }
  dispose() { this.peer.dispose() }
}
export class SamebenchSDK {
  constructor(
    readonly auth: AuthService,
    readonly workspaces: WorkspaceService,
    readonly voice: VoiceService,
  ) {}
}
export function createSDK(desk: DeskTransport, login: LoginTransport, peer: PeerController) {
  return new SamebenchSDK(new AuthService(login), new WorkspaceService(desk),
                          new VoiceService(desk, peer))
}
