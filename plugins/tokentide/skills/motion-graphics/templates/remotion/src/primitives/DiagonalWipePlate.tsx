import React from 'react';
import { AbsoluteFill, Easing, interpolate, useCurrentFrame } from 'remotion';

interface DiagonalWipePlateProps {
  children: React.ReactNode;
  startFrame?: number;
  endFrame?: number;
  arrowColor?: string;
}

export const DiagonalWipePlate: React.FC<DiagonalWipePlateProps> = ({
  children,
  startFrame = 8,
  endFrame = 56,
  arrowColor = '#3489FF',
}) => {
  const frame = useCurrentFrame();
  const prog = interpolate(frame, [startFrame, endFrame], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.bezier(0.22, 1, 0.36, 1),
  });

  // Diagonal reveal polygon from bottom-left (0, 92%) up to right-upper (92%, 28%)
  const tipX = interpolate(prog, [0, 1], [0, 92]);
  const tipY = interpolate(prog, [0, 1], [96, 28]);

  return (
    <AbsoluteFill>
      <AbsoluteFill
        style={{
          clipPath: `polygon(0% 100%, 0% 96%, ${tipX}% ${tipY}%, 100% ${tipY}%, 100% 100%)`,
        }}
      >
        {children}
      </AbsoluteFill>
      <svg
        width="1920"
        height="1080"
        viewBox="0 0 1920 1080"
        style={{ position: 'absolute', inset: 0, pointerEvents: 'none' }}
      >
        <defs>
          <filter id="arrowGlow">
            <feGaussianBlur stdDeviation="6" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        <line
          x1={0}
          y1={1036}
          x2={(tipX / 100) * 1920}
          y2={(tipY / 100) * 1080}
          stroke={arrowColor}
          strokeWidth="18"
          strokeLinecap="round"
          filter="url(#arrowGlow)"
        />
      </svg>
    </AbsoluteFill>
  );
};
