import React from 'react';
import { AbsoluteFill, Loop, OffthreadVideo, staticFile, useCurrentFrame } from 'remotion';
import { DEFAULT_BRAND } from '../theme';

interface AmbientBackdropProps {
  backdropVideo?: string;
  backdropLoopFrames?: number;
  transparentBg?: boolean;
  bgDark?: string;
  bgDeep?: string;
  accentBlue?: string;
  leftVignette?: boolean;
}

export const AmbientBackdrop: React.FC<AmbientBackdropProps> = ({
  backdropVideo,
  backdropLoopFrames = 290,
  transparentBg = false,
  bgDark = DEFAULT_BRAND.bgDark,
  bgDeep = DEFAULT_BRAND.bgDeep,
  accentBlue = DEFAULT_BRAND.accentBlue,
  leftVignette = true,
}) => {
  const frame = useCurrentFrame();
  if (transparentBg) {
    return null;
  }

  const driftX = Math.sin(frame * 0.012) * 3.5;
  const driftY = Math.cos(frame * 0.009) * 2.5;

  return (
    <AbsoluteFill style={{ backgroundColor: bgDark, overflow: 'hidden' }}>
      {/* Layered studio radial base */}
      <AbsoluteFill
        style={{
          background: `radial-gradient(ellipse 75% 75% at ${66 + driftX}% ${48 + driftY}%, ${bgDeep} 0%, ${bgDark} 68%, #020A1A 100%)`,
        }}
      />

      {/* Tokentide seamless looping atmospheric video plate */}
      {backdropVideo ? (
        <AbsoluteFill style={{ opacity: 0.44, mixBlendMode: 'screen' }}>
          <Loop durationInFrames={backdropLoopFrames}>
            <OffthreadVideo
              src={staticFile(backdropVideo)}
              muted
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'cover',
                transform: 'scale(1.04)',
                filter: 'saturate(1.15) contrast(1.08)',
              }}
            />
          </Loop>
        </AbsoluteFill>
      ) : null}

      {/* Soft cobalt ambient light bloom */}
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at ${74 - driftX * 0.6}% ${50 + driftY}%, ${accentBlue}40 0%, transparent 52%)`,
          pointerEvents: 'none',
        }}
      />

      {/* Directional left-side vignette for clean editable copy contrast */}
      {leftVignette ? (
        <AbsoluteFill
          style={{
            background: `linear-gradient(96deg, ${bgDark}F6 0%, ${bgDark}E6 34%, ${bgDark}80 56%, transparent 78%)`,
            pointerEvents: 'none',
          }}
        />
      ) : null}

      {/* Subtle cinema edge vignette */}
      <AbsoluteFill
        style={{
          boxShadow: 'inset 0 0 180px rgba(1, 7, 20, 0.72)',
          pointerEvents: 'none',
        }}
      />
    </AbsoluteFill>
  );
};
