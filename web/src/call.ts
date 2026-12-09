import {
  DisconnectReason,
  type LocalAudioTrack,
  type Participant,
  type RemoteAudioTrack,
  type RemoteParticipant,
  type RemoteTrack,
  Room,
  RoomEvent,
  Track,
} from "livekit-client";

import type { CallState } from "./record";
import type { Speaker } from "./voice";

export type CallEvents = {
  connected(): void;
  ended(reason: string): void;
  agentJoined(): void;
  agentState(state: string): void;
  callState(state: CallState): void;
  transcript(id: string, speaker: Speaker, text: string, final: boolean): void;
  track(speaker: Speaker, track: LocalAudioTrack | RemoteAudioTrack): void;
  micFailed(reason: string): void;
};

const AGENT_STATE = "lk.agent.state";
const CALL_STATE = "voicemail.state";

/** One call: a fresh LiveKit room with the caller's microphone; the voicemail agent joins it by itself. */
export class Call {
  private room: Room | undefined;
  private audio: HTMLMediaElement[] = [];

  constructor(private readonly on: CallEvents) {}

  get micEnabled(): boolean {
    return this.room?.localParticipant.isMicrophoneEnabled ?? false;
  }

  async start(deviceId?: string): Promise<void> {
    const res = await fetch("/api/token");
    const body = await res.json();
    if (!res.ok) throw new Error(body.error ?? `token: HTTP ${res.status}`);

    const room = new Room({
      audioCaptureDefaults: { deviceId, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    this.room = room;
    room.registerTextStreamHandler("lk.transcription", (reader, sender) => {
      const speaker: Speaker = sender.identity === room.localParticipant.identity ? "caller" : "agent";
      const id = reader.info.attributes?.["lk.segment_id"] ?? reader.info.id;
      void (async () => {
        // The agent streams its words as they are spoken; the caller's text comes again in full with every update
        let text = "";
        for await (const chunk of reader) {
          text += chunk;
          this.on.transcript(id, speaker, text, false);
        }
        const final = reader.info.attributes?.["lk.transcription_final"] === "true" || speaker === "agent";
        this.on.transcript(id, speaker, text, final);
      })();
    });
    room
      .on(RoomEvent.ParticipantConnected, (p) => this.watch(p))
      .on(RoomEvent.ParticipantAttributesChanged, (_changed, p) => this.readAttributes(p))
      .on(RoomEvent.TrackSubscribed, (track: RemoteTrack, _pub, p: RemoteParticipant) => {
        if (track.kind !== Track.Kind.Audio || !p.isAgent) return;
        const el = track.attach();
        el.hidden = true;
        document.body.append(el);
        this.audio.push(el);
        this.on.track("agent", track as RemoteAudioTrack);
      })
      .on(RoomEvent.Disconnected, (reason?: DisconnectReason) => {
        this.cleanup();
        this.on.ended(
          reason === DisconnectReason.ROOM_DELETED
            ? "De voicemail heeft opgehangen."
            : reason === DisconnectReason.CLIENT_INITIATED
              ? "Je hebt opgehangen."
              : "Verbinding verbroken.",
        );
      });

    await room.connect(body.url, body.token);
    this.on.connected();
    room.remoteParticipants.forEach((p) => this.watch(p));
    await room.startAudio();
    try {
      await room.localParticipant.setMicrophoneEnabled(true);
      const mic = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.audioTrack;
      if (mic) this.on.track("caller", mic as LocalAudioTrack);
    } catch (err) {
      // Without a microphone the call still runs: the caller hears the voicemail and sees what it does
      this.on.micFailed(err instanceof Error ? err.message : String(err));
    }
  }

  async hangUp(): Promise<void> {
    await this.room?.disconnect();
  }

  async toggleMic(): Promise<boolean> {
    const lp = this.room?.localParticipant;
    if (!lp) return false;
    await lp.setMicrophoneEnabled(!lp.isMicrophoneEnabled);
    return lp.isMicrophoneEnabled;
  }

  async switchMic(deviceId: string): Promise<void> {
    await this.room?.switchActiveDevice("audioinput", deviceId);
  }

  private watch(p: Participant): void {
    if (!p.isAgent) return;
    this.on.agentJoined();
    this.readAttributes(p);
  }

  private readAttributes(p: Participant): void {
    if (!p.isAgent) return;
    const state = p.attributes[AGENT_STATE];
    if (state) this.on.agentState(state);
    const call = p.attributes[CALL_STATE];
    if (call) {
      try {
        this.on.callState(JSON.parse(call) as CallState);
      } catch {
        // A malformed state is skipped; the next update replaces it
      }
    }
  }

  private cleanup(): void {
    this.audio.forEach((el) => el.remove());
    this.audio = [];
    this.room?.unregisterTextStreamHandler("lk.transcription");
    this.room = undefined;
  }
}
