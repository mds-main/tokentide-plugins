import React from 'react';
import { Easing, interpolate, spring, useCurrentFrame, useVideoConfig } from 'remotion';
import { FONT_STACK } from '../theme';
import { CopyBlock } from '../types';

interface EditableCopyOverlayProps {
  showText: boolean;
  copy: CopyBlock;
  enterFrame?: number;
}

export const EditableCopyOverlay: React.FC<EditableCopyOverlayProps> = ({
  showText,
  copy,
  enterFrame = 10,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  if (!showText) {
    return null;
  }

  const f = Math.max(0, frame - enterFrame);
  const statProg = spring({ frame: f, fps, config: { damping: 18, stiffness: 120 } });
  const headProg = spring({ frame: Math.max(0, f - 6), fps, config: { damping: 18, stiffness: 115 } });
  const subProg = interpolate(f, [14, 34], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });

  return (
    <div
      style={{
        position: 'absolute',
        left: copy.left ?? 108,
        top: copy.top ?? 220,
        maxWidth: copy.maxWidth ?? 760,
        fontFamily: FONT_STACK,
        color: '#FFFFFF',
        pointerEvents: 'none',
        zIndex: 40,
      }}
    >
      {copy.eyebrow ? (
        <div
          style={{
            fontSize: 32,
            fontWeight: 700,
            letterSpacing: '-0.02em',
            color: 'rgba(255,255,255,0.88)',
            marginBottom: 14,
            opacity: statProg,
            transform: `translateY(${interpolate(statProg, [0, 1], [18, 0])}px)`,
          }}
        >
          {copy.eyebrow}
        </div>
      ) : null}

      {copy.stat ? (
        <div
          style={{
            fontSize: 210,
            fontWeight: 900,
            lineHeight: 0.9,
            letterSpacing: '-0.055em',
            color: copy.statAccentColor ?? '#FFFFFF',
            marginBottom: 24,
            opacity: statProg,
            transform: `translateY(${interpolate(statProg, [0, 1], [34, 0])}px)`,
            textShadow: '0 14px 40px rgba(2, 10, 28, 0.55)',
          }}
        >
          {copy.stat}
        </div>
      ) : null}

      <div
        style={{
          fontSize: copy.stat ? 46 : 84,
          fontWeight: copy.stat ? 600 : 850,
          lineHeight: copy.stat ? 1.24 : 1.04,
          letterSpacing: copy.stat ? '-0.02em' : '-0.038em',
          color: '#FFFFFF',
          whiteSpace: 'pre-line',
          opacity: headProg,
          transform: `translateY(${interpolate(headProg, [0, 1], [28, 0])}px)`,
          textShadow: '0 10px 32px rgba(2, 10, 28, 0.5)',
        }}
      >
        {copy.headline}
      </div>

      {copy.subcopy ? (
        <div
          style={{
            marginTop: 28,
            fontSize: 44,
            fontWeight: 500,
            lineHeight: 1.28,
            letterSpacing: '-0.015em',
            color: 'rgba(232, 241, 255, 0.92)',
            whiteSpace: 'pre-line',
            opacity: subProg,
            transform: `translateY(${interpolate(subProg, [0, 1], [20, 0])}px)`,
          }}
        >
          {copy.subcopy}
        </div>
      ) : null}
    </div>
  );
};
