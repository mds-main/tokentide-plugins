import React from 'react';
import {
  AbsoluteFill,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { FONT_STACK } from '../theme';

export interface DeviceSlot {
  id: string;
  kind: 'tv' | 'laptop' | 'tablet' | 'phone';
  label: string;
  x: number;
  y: number;
  width: number;
  height: number;
  enterFrame?: number;
}

interface DeviceEcosystemProps {
  syncedVideo: string;
  devices: DeviceSlot[];
  accentCyan?: string;
}

export const DeviceEcosystem: React.FC<DeviceEcosystemProps> = ({
  syncedVideo,
  devices,
  accentCyan = '#4BE0FF',
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  return (
    <AbsoluteFill style={{ pointerEvents: 'none', fontFamily: FONT_STACK }}>
      {devices.map((dev, idx) => {
        const enter = spring({
          frame: Math.max(0, frame - (dev.enterFrame ?? idx * 8)),
          fps,
          config: { damping: 16, stiffness: 120 },
        });
        const floatY = Math.sin(frame * 0.032 + idx * 1.4) * 4;
        const radius = dev.kind === 'phone' ? 28 : dev.kind === 'tablet' ? 20 : 12;
        const bezel = dev.kind === 'phone' ? 10 : 12;

        return (
          <div
            key={dev.id}
            style={{
              position: 'absolute',
              left: dev.x,
              top: dev.y + floatY,
              width: dev.width,
              height: dev.height,
              borderRadius: radius,
              background: 'linear-gradient(155deg, #25344E 0%, #0D1626 100%)',
              padding: bezel,
              border: '1.5px solid rgba(180, 214, 255, 0.32)',
              boxShadow:
                '0 28px 70px rgba(2, 10, 28, 0.72), 0 0 28px rgba(75, 224, 255, 0.14), inset 0 1px 1px rgba(255,255,255,0.35)',
              transform: `scale(${interpolate(enter, [0, 1], [0.85, 1])}) translateY(${interpolate(enter, [0, 1], [40, 0])}px)`,
              opacity: enter,
            }}
          >
            <div
              style={{
                width: '100%',
                height: '100%',
                borderRadius: Math.max(6, radius - 6),
                overflow: 'hidden',
                position: 'relative',
                background: '#081428',
              }}
            >
              <OffthreadVideo
                src={staticFile(syncedVideo)}
                muted
                style={{ width: '100%', height: '100%', objectFit: 'cover' }}
              />
              <div
                style={{
                  position: 'absolute',
                  left: 10,
                  bottom: 10,
                  padding: '4px 10px',
                  borderRadius: 99,
                  background: 'rgba(5, 16, 36, 0.78)',
                  border: `1px solid ${accentCyan}55`,
                  color: '#EAF4FF',
                  fontSize: 12,
                  fontWeight: 700,
                }}
              >
                {dev.label}
              </div>
            </div>
          </div>
        );
      })}
    </AbsoluteFill>
  );
};
