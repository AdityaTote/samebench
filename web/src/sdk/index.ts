import {
  AuthTransport,
  DeskError,
  DeskTransport,
  deskClient,
  trustedUrl,
} from "./http";
import { GoogleLinkService } from "./oauth";
import { ProfileService } from "./profile";
import { ResultService } from "./results";
import { SessionService } from "./sessions";
import { SourceService } from "./sources";
import { StorageTransport } from "./storage";
import { VoiceService } from "./voice";
import { WorkspaceService } from "./workspaces";

export class SamebenchSDK {
  constructor(
    readonly auth: AuthTransport,
    readonly profile: ProfileService,
    readonly workspaces: WorkspaceService,
    readonly sources: SourceService,
    readonly sessions: SessionService,
    readonly results: ResultService,
    readonly googleLink: GoogleLinkService,
    readonly voice: VoiceService,
  ) {}
}

export function createSDK(address: string) {
  const url = trustedUrl(address);
  if (url.pathname !== "/" || url.search)
    throw new DeskError("Configure a Desk origin without a path.", "CONFIG");
  const auth = new AuthTransport(
    new DeskTransport(deskClient(url.origin, true, 10_000)),
  );
  const desk = new DeskTransport(deskClient(url.origin, false, 15_000), auth);
  const accountOAuth = new DeskTransport(
    deskClient(url.origin, true, 15_000),
    auth,
  );
  const storage = new StorageTransport();
  return new SamebenchSDK(
    auth,
    new ProfileService(desk, auth, storage),
    new WorkspaceService(desk),
    new SourceService(desk, storage),
    new SessionService(desk),
    new ResultService(desk),
    new GoogleLinkService(accountOAuth),
    new VoiceService(process.env.NEXT_PUBLIC_TUTOR_ORIGIN),
  );
}
