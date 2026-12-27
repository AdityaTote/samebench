"use client";

import { useEffect, useRef, useState } from "react";

type Mic =
  | { state: "idle" | "checking" }
  | { state: "ready"; label: string }
  | { state: "blocked"; message: string };

export function useMicrophone() {
  const [mic, setMic] = useState<Mic>({ state: "idle" });
  const stream = useRef<MediaStream | null>(null);
  const generation = useRef(0);

  useEffect(() => {
    // Cache Components may restore this screen with local state retained after
    // its preview track was stopped on navigation.
    setMic({ state: "idle" });
    return () => {
      generation.current++;
      for (const track of stream.current?.getTracks() ?? []) track.stop();
      stream.current = null;
    };
  }, []);

  async function check() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setMic({
        state: "blocked",
        message:
          "Microphone access requires a supported browser and a secure connection.",
      });
      return;
    }
    const request = ++generation.current;
    setMic({ state: "checking" });
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
        video: false,
      });
      if (request !== generation.current) {
        for (const track of media.getTracks()) track.stop();
        return;
      }
      const track = media.getAudioTracks()[0];
      if (!track || track.readyState !== "live") {
        for (const item of media.getTracks()) item.stop();
        setMic({
          state: "blocked",
          message: "No working microphone was found.",
        });
        return;
      }
      stream.current = media;
      track.enabled = false;
      track.onended = () => {
        if (stream.current !== media) return;
        stream.current = null;
        setMic({
          state: "blocked",
          message:
            "The microphone disconnected. Check it again before joining.",
        });
      };
      setMic({ state: "ready", label: track.label || "Microphone" });
    } catch (error) {
      if (request !== generation.current) return;
      const name = error instanceof DOMException ? error.name : "";
      const message =
        name === "NotAllowedError"
          ? "Allow microphone access in your browser settings, then try again."
          : name === "NotFoundError" || name === "OverconstrainedError"
            ? "No microphone found. Connect a microphone and try again."
            : "The microphone is unavailable. Check that it is connected and not in use.";
      setMic({ state: "blocked", message });
    }
  }

  function take() {
    const media = stream.current;
    stream.current = null;
    setMic({ state: "idle" });
    for (const track of media?.getTracks() ?? []) track.onended = null;
    return media;
  }

  return { mic, check, take, current: () => stream.current };
}
