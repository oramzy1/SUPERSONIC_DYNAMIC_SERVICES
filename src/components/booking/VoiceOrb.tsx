import { motion, useReducedMotion } from "framer-motion";

type Props = {
  state: "idle" | "speaking" | "listening" | "thinking";
  /** Increments on every spoken word: drives the "talking" pulse. */
  tick: number;
  size?: number;
  /** Real microphone level 0..1 while listening (bars follow your voice). */
  level?: number;
};

/** The assistant's presence: a soft orb in the site's primary colour.
 * idle = slow breathing, speaking = pulses with each word, listening = ripples outward. */
export function VoiceOrb({ state, tick, size = 120, level }: Props) {
  const reduce = useReducedMotion();
  const pulse = state === "speaking" && !reduce ? 1 + ((tick % 3) + 1) * 0.035 : 1;

  return (
    <div
      className="relative grid place-items-center"
      style={{ width: size * 1.9, height: size * 1.9 }}
      aria-hidden="true"
    >
      {/* Listening ripples */}
      {state === "listening" &&
        !reduce &&
        [0, 1, 2].map((i) => (
          <motion.span
            key={i}
            className="absolute rounded-full border border-primary/40"
            style={{ width: size, height: size }}
            initial={{ scale: 1, opacity: 0.6 }}
            animate={{ scale: 1.85, opacity: 0 }}
            transition={{ duration: 2.2, repeat: Infinity, delay: i * 0.73, ease: "easeOut" }}
          />
        ))}

      {/* Soft glow */}
      <motion.span
        className="absolute rounded-full bg-primary/25 blur-2xl"
        style={{ width: size * 1.35, height: size * 1.35 }}
        animate={
          reduce
            ? undefined
            : {
                scale:
                  state === "idle"
                    ? [1, 1.08, 1]
                    : state === "listening"
                      ? [1.05, 1.18, 1.05]
                      : 1.12,
              }
        }
        transition={{
          duration: state === "listening" ? 1.6 : 4,
          repeat: Infinity,
          ease: "easeInOut",
        }}
      />

      {/* Core */}
      <motion.div
        className="relative rounded-full overflow-hidden shadow-[0_20px_60px_-20px_var(--primary)]"
        style={{
          width: size,
          height: size,
          background:
            "radial-gradient(circle at 32% 28%, color-mix(in oklab, var(--primary) 45%, white) 0%, var(--primary) 55%, color-mix(in oklab, var(--primary) 70%, black) 100%)",
        }}
        animate={reduce ? undefined : { scale: state === "idle" ? [1, 1.03, 1] : pulse }}
        transition={
          state === "idle"
            ? { duration: 4, repeat: Infinity, ease: "easeInOut" }
            : { type: "spring", stiffness: 420, damping: 14 }
        }
      >
        {/* Slow swirling sheen */}
        {!reduce && (
          <motion.span
            className="absolute -inset-1/4 opacity-60"
            style={{
              background:
                "conic-gradient(from 0deg, transparent 0deg, color-mix(in oklab, white 55%, transparent) 70deg, transparent 140deg, transparent 360deg)",
            }}
            animate={{ rotate: 360 }}
            transition={{
              duration: state === "idle" ? 14 : state === "thinking" ? 2.5 : 7,
              repeat: Infinity,
              ease: "linear",
            }}
          />
        )}
        {/* Voice bars while listening or speaking */}
        {(state === "listening" || state === "speaking") && (
          <div className="absolute inset-0 flex items-center justify-center gap-[5%]">
            {[0, 1, 2, 3, 4].map((i) => (
              <motion.span
                key={i}
                className="w-[6%] rounded-full bg-white/85"
                initial={{ height: "12%" }}
                animate={
                  reduce
                    ? { height: "22%" }
                    : state === "listening" && level !== undefined
                      ? {
                          height: `${14 + Math.min(1, level * (0.7 + ((i * 37) % 60) / 100)) * 56}%`,
                        }
                      : state === "listening"
                        ? { height: ["14%", `${28 + ((i * 17) % 22)}%`, "14%"] }
                        : { height: `${16 + (((tick + i * 2) * 13) % 26)}%` }
                }
                transition={
                  state === "listening" && level !== undefined
                    ? { type: "spring", stiffness: 600, damping: 20 }
                    : state === "listening"
                      ? { duration: 0.9 + i * 0.12, repeat: Infinity, ease: "easeInOut" }
                      : { type: "spring", stiffness: 500, damping: 18 }
                }
              />
            ))}
          </div>
        )}
      </motion.div>
    </div>
  );
}
