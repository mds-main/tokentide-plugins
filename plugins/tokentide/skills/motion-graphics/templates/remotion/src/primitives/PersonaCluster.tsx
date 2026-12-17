import React from 'react';
import {
  AbsoluteFill,
  Img,
  Loop,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { FONT_STACK } from '../theme';
import { PersonaNode } from '../types';

interface PersonaClusterProps {
  center: [number, number];
  radius: number;
  nodes: PersonaNode[];
  showRoleLabels?: boolean;
  accentCyan?: string;
}

export const PersonaCluster: React.FC<PersonaClusterProps> = ({
  center,
  radius,
  nodes,
  showRoleLabels = false,
  accentCyan = '#4BE0FF',
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const [cx, cy] = center;
  const diameter = radius * 2;
  const sphereIn = spring({
    frame: Math.max(0, frame - 4),
    fps,
    config: { damping: 18, stiffness: 95, mass: 1.0 },
  });
  const sphereScale = interpolate(sphereIn, [0, 1], [0.88, 1]);
  const sphereBreath = 1 + Math.sin(frame * 0.025) * 0.01;

  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      {/* Outer glowing glassmorphic B2B audience cluster sphere */}
      <div
        style={{
          position: 'absolute',
          left: cx - radius,
          top: cy - radius,
          width: diameter,
          height: diameter,
          borderRadius: '50%',
          background:
            'radial-gradient(circle at 38% 34%, rgba(36, 108, 212, 0.34) 0%, rgba(16, 56, 128, 0.36) 58%, rgba(10, 38, 92, 0.56) 100%)',
          border: '2px solid rgba(110, 178, 255, 0.52)',
          boxShadow:
            '0 0 85px rgba(24, 114, 232, 0.32), inset 0 0 70px rgba(75, 224, 255, 0.14), inset 0 2px 3px rgba(255,255,255,0.22)',
          transform: `scale(${sphereScale * sphereBreath})`,
          opacity: sphereIn,
        }}
      >
        {/* Subtle inner concentric orbital rings */}
        <div
          style={{
            position: 'absolute',
            inset: '14%',
            borderRadius: '50%',
            border: '1px dashed rgba(110, 190, 255, 0.16)',
            transform: `rotate(${frame * 0.08}deg)`,
          }}
        />

        {/* Persona nodes inside cluster */}
        {nodes.map((node, idx) => {
          const nx = node.x * diameter;
          const ny = node.y * diameter;
          const phase = node.orbitPhase ?? idx * 1.17;
          const driftAmp = node.isTarget ? 2.5 : 5.5;
          const dx = Math.sin(frame * 0.028 + phase) * driftAmp;
          const dy = Math.cos(frame * 0.024 + phase * 1.3) * driftAmp;

          const igniteFrame = node.igniteAtFrame ?? 9999;
          const isIgnited = Boolean(node.isTarget && frame >= igniteFrame);
          const igniteSpring = node.isTarget
            ? spring({
                frame: Math.max(0, frame - igniteFrame),
                fps,
                config: { damping: 13, stiffness: 150, mass: 0.85 },
              })
            : 0;

          const nodeAppear = spring({
            frame: Math.max(0, frame - (8 + idx * 2)),
            fps,
            config: { damping: 18, stiffness: 130 },
          });

          const popScale = node.isTarget
            ? interpolate(igniteSpring, [0, 0.5, 1], [1.0, 1.13, 1.07])
            : 1.0;
          const grayscaleAmt = node.isTarget ? interpolate(igniteSpring, [0, 1], [100, 0]) : 100;
          const brightnessAmt = node.isTarget ? interpolate(igniteSpring, [0, 1], [0.78, 1.06]) : 0.72;
          const videoOpacity = node.isTarget && node.video
            ? interpolate(frame, [igniteFrame, igniteFrame + 16], [0, 1], {
                extrapolateLeft: 'clamp',
                extrapolateRight: 'clamp',
              })
            : 0;

          // Shockwave ring on pulse hit
          const rippleProgress = node.isTarget
            ? interpolate(frame, [igniteFrame, igniteFrame + 38], [0, 1], {
                extrapolateLeft: 'clamp',
                extrapolateRight: 'clamp',
              })
            : 0;
          const rippleScale = interpolate(rippleProgress, [0, 1], [0.95, 1.85]);
          const rippleOpacity = interpolate(rippleProgress, [0, 0.15, 1], [0, 0.85, 0]);

          const d = node.radius * 2;

          return (
            <div
              key={node.id}
              style={{
                position: 'absolute',
                left: nx - node.radius + dx,
                top: ny - node.radius + dy,
                width: d,
                height: d,
                transform: `scale(${nodeAppear * popScale})`,
                opacity: nodeAppear,
                zIndex: node.isTarget ? 10 : 2,
              }}
            >
              {/* Shockwave ripple ring when cyan beam strikes */}
              {isIgnited && rippleProgress < 1 ? (
                <div
                  style={{
                    position: 'absolute',
                    inset: -6,
                    borderRadius: '50%',
                    border: `3px solid ${accentCyan}`,
                    transform: `scale(${rippleScale})`,
                    opacity: rippleOpacity,
                    boxShadow: `0 0 24px ${accentCyan}`,
                  }}
                />
              ) : null}

              {/* Portrait circle container */}
              <div
                style={{
                  width: '100%',
                  height: '100%',
                  borderRadius: '50%',
                  overflow: 'hidden',
                  position: 'relative',
                  border: isIgnited
                    ? '4.5px solid #5EC4FF'
                    : node.isTarget
                    ? '2.5px solid rgba(130, 184, 240, 0.42)'
                    : '1.5px solid rgba(150, 190, 235, 0.25)',
                  boxShadow: isIgnited
                    ? `0 0 38px rgba(75, 224, 255, 0.55), 0 14px 34px rgba(2, 10, 28, 0.65)`
                    : '0 10px 24px rgba(2, 10, 28, 0.48)',
                  backgroundColor: '#0B1D3B',
                }}
              >
                {/* Sharp portrait still (base layer) */}
                <Img
                  src={staticFile(node.image)}
                  style={{
                    width: '100%',
                    height: '100%',
                    objectFit: 'cover',
                    filter: `grayscale(${grayscaleAmt}%) brightness(${brightnessAmt})`,
                  }}
                />

                {/* Tokentide Living Portrait micro-video awakens on signal arrival! */}
                {node.isTarget && node.video && frame >= igniteFrame - 4 ? (
                  <div
                    style={{
                      position: 'absolute',
                      inset: 0,
                      opacity: videoOpacity,
                    }}
                  >
                    <Loop durationInFrames={288}>
                      <OffthreadVideo
                        src={staticFile(node.video)}
                        muted
                        style={{
                          width: '100%',
                          height: '100%',
                          objectFit: 'cover',
                        }}
                      />
                    </Loop>
                  </div>
                ) : null}
              </div>

              {/* Optional clean role pill (only when showRoleLabels=true) */}
              {showRoleLabels && node.isTarget && node.roleLabel && isIgnited ? (
                <div
                  style={{
                    position: 'absolute',
                    top: d - 12,
                    left: '50%',
                    transform: `translateX(-50%) scale(${igniteSpring})`,
                    background: 'linear-gradient(180deg, #1E7AF3 0%, #0E56BD 100%)',
                    color: '#FFFFFF',
                    fontFamily: FONT_STACK,
                    fontSize: 15,
                    fontWeight: 700,
                    padding: '6px 14px',
                    borderRadius: 99,
                    whiteSpace: 'nowrap',
                    border: '1px solid rgba(155, 224, 255, 0.55)',
                    boxShadow: '0 8px 22px rgba(3, 12, 30, 0.55)',
                  }}
                >
                  {node.roleLabel}
                </div>
              ) : null}
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
