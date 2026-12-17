import React from 'react';
import { AbsoluteFill, Easing, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { SignalBeam } from '../types';

function cubicBezierPoint(
  p0: [number, number],
  p1: [number, number],
  p2: [number, number],
  p3: [number, number],
  t: number
): [number, number] {
  const u = 1 - t;
  const tt = t * t;
  const uu = u * u;
  const uuu = uu * u;
  const ttt = tt * t;
  const x = uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0];
  const y = uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1];
  return [x, y];
}

interface SignalPathNetworkProps {
  hubPosition: [number, number];
  beams: SignalBeam[];
  accentCyan?: string;
}

export const SignalPathNetwork: React.FC<SignalPathNetworkProps> = ({
  hubPosition,
  beams,
  accentCyan = '#4BE0FF',
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const hubSpring = spring({
    frame: Math.max(0, frame - 8),
    fps,
    config: { damping: 14, stiffness: 140, mass: 0.85 },
  });
  const hubScale = interpolate(hubSpring, [0, 1], [0.65, 1]);
  const hubPulse = 1 + Math.sin(frame * 0.08) * 0.035;
  const [hx, hy] = hubPosition;

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <svg width="1920" height="1080" viewBox="0 0 1920 1080" fill="none">
        <defs>
          <filter id="cyanBloom" x="-40%" y="-40%" width="180%" height="180%">
            <feGaussianBlur stdDeviation="8" result="blur1" />
            <feGaussianBlur stdDeviation="2.5" result="blur2" />
            <feMerge>
              <feMergeNode in="blur1" />
              <feMergeNode in="blur2" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
          <radialGradient id="orbGrad" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#FFFFFF" stopOpacity="1" />
            <stop offset="40%" stopColor={accentCyan} stopOpacity="0.95" />
            <stop offset="100%" stopColor={accentCyan} stopOpacity="0" />
          </radialGradient>
          <radialGradient id="hubGlow" cx="50%" cy="50%" r="50%">
            <stop offset="0%" stopColor="#2E96FF" stopOpacity="0.58" />
            <stop offset="55%" stopColor="#0A66C2" stopOpacity="0.18" />
            <stop offset="100%" stopColor="#0A66C2" stopOpacity="0" />
          </radialGradient>
        </defs>

        {/* Ambient glow behind source hub */}
        <circle cx={hx} cy={hy} r={145 * hubPulse} fill="url(#hubGlow)" opacity={hubSpring} />

        {/* Animated dotted Bezier signal paths + traveling comet pulses */}
        {beams.map((beam, idx) => {
          const d = `M ${beam.from[0]} ${beam.from[1]} C ${beam.cp1[0]} ${beam.cp1[1]}, ${beam.cp2[0]} ${beam.cp2[1]}, ${beam.to[0]} ${beam.to[1]}`;
          const drawProgress = interpolate(frame, [beam.startFrame, beam.arriveFrame], [0, 1], {
            extrapolateLeft: 'clamp',
            extrapolateRight: 'clamp',
            easing: Easing.bezier(0.32, 0.04, 0.25, 1),
          });
          const pathLen = 1350;
          const dashReveal = pathLen * (1 - drawProgress);
          const flowShift = -(frame * 1.65);

          // Primary comet traveling along path to arrive at exact arriveFrame
          const cometVisible = frame >= beam.startFrame && frame <= beam.arriveFrame + 22;
          const cometPos = cubicBezierPoint(beam.from, beam.cp1, beam.cp2, beam.to, drawProgress);
          const cometOpacity =
            frame > beam.arriveFrame
              ? interpolate(frame, [beam.arriveFrame, beam.arriveFrame + 20], [1, 0], {
                  extrapolateRight: 'clamp',
                })
              : interpolate(frame, [beam.startFrame, beam.startFrame + 8], [0, 1], {
                  extrapolateRight: 'clamp',
                });

          // Continuous repeating data pulse after ignition
          const postPulseCycle = ((frame - beam.arriveFrame + idx * 24) % 96) / 96;
          const showPostPulse = frame > beam.arriveFrame + 16;
          const postPos = cubicBezierPoint(
            beam.from,
            beam.cp1,
            beam.cp2,
            beam.to,
            Math.max(0, Math.min(1, postPulseCycle))
          );

          return (
            <g key={beam.id}>
              {/* Masked reveal path for dotted line */}
              <clipPath id={`beamMask-${beam.id}`}>
                <rect
                  x={Math.min(beam.from[0], beam.to[0]) - 60}
                  y={0}
                  width={Math.max(0, (beam.to[0] - beam.from[0] + 120) * drawProgress)}
                  height={1080}
                />
              </clipPath>

              {/* Soft glowing under-stroke */}
              <path
                d={d}
                stroke={accentCyan}
                strokeWidth="5"
                strokeOpacity="0.16"
                strokeDasharray={pathLen}
                strokeDashoffset={dashReveal}
                strokeLinecap="round"
              />

              {/* Crisp marching cyan dots */}
              <path
                d={d}
                stroke={accentCyan}
                strokeWidth="5.4"
                strokeLinecap="round"
                strokeDasharray="1 17"
                strokeDashoffset={flowShift}
                clipPath={`url(#beamMask-${beam.id})`}
                filter="url(#cyanBloom)"
                opacity={0.98}
              />

              {/* Glowing arrival dot anchored at target */}
              {frame >= beam.arriveFrame ? (
                <circle
                  cx={beam.to[0]}
                  cy={beam.to[1]}
                  r={10}
                  fill="url(#orbGrad)"
                  opacity={0.9}
                />
              ) : null}

              {/* Leading ignition comet */}
              {cometVisible ? (
                <g opacity={cometOpacity}>
                  <circle cx={cometPos[0]} cy={cometPos[1]} r={26} fill="url(#orbGrad)" />
                  <circle cx={cometPos[0]} cy={cometPos[1]} r={7} fill="#FFFFFF" />
                </g>
              ) : null}

              {/* Subtle recurring pulse traveling along lit beam */}
              {showPostPulse ? (
                <g opacity={Math.sin(postPulseCycle * Math.PI) * 0.72}>
                  <circle cx={postPos[0]} cy={postPos[1]} r={16} fill="url(#orbGrad)" />
                  <circle cx={postPos[0]} cy={postPos[1]} r={4} fill="#FFFFFF" />
                </g>
              ) : null}
            </g>
          );
        })}

        {/* Source emitter glow dot */}
        <circle cx={hx + 72} cy={hy} r={13} fill="url(#orbGrad)" opacity={hubSpring} />
        <circle cx={hx + 72} cy={hy} r={4.5} fill="#FFFFFF" opacity={hubSpring} />
      </svg>

      {/* Crisp LinkedIn vector hub badge */}
      <div
        style={{
          position: 'absolute',
          left: hx - 64,
          top: hy - 64,
          width: 128,
          height: 128,
          borderRadius: 24,
          background: 'linear-gradient(145deg, #2784F5 0%, #0A66C2 62%, #084E96 100%)',
          boxShadow:
            '0 24px 60px rgba(10, 102, 194, 0.55), 0 0 36px rgba(75, 224, 255, 0.25), inset 0 2px 2px rgba(255,255,255,0.45)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          transform: `scale(${hubScale})`,
          opacity: hubSpring,
        }}
      >
        <svg width="82" height="82" viewBox="0 0 48 48" fill="none">
          <path
            d="M15.2 19.6H10.4V35.2H15.2V19.6ZM12.8 11.8C11.2 11.8 10 13 10 14.6C10 16.2 11.2 17.4 12.8 17.4C14.4 17.4 15.6 16.2 15.6 14.6C15.6 13 14.4 11.8 12.8 11.8ZM38 26.2C38 21.4 35.4 19.2 31.8 19.2C29.1 19.2 27.6 20.7 26.9 21.9V19.6H22.2C22.3 21 22.2 35.2 22.2 35.2H26.9V26.6C26.9 26.1 27 25.6 27.2 25.3C27.6 24.4 28.5 23.4 30.1 23.4C32.2 23.4 33.2 24.9 33.2 27.1V35.2H38V26.2Z"
            fill="white"
          />
        </svg>
      </div>
    </AbsoluteFill>
  );
};
