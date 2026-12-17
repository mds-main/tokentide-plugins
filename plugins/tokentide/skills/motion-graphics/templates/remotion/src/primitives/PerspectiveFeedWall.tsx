import React from 'react';
import {
  AbsoluteFill,
  Easing,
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
import { FeedCardItem } from '../types';

const LinkedInBadge: React.FC<{ size?: number }> = ({ size = 40 }) => (
  <svg width={size} height={size} viewBox="0 0 48 48" fill="none">
    <rect width="48" height="48" rx="9" fill="#0A66C2" />
    <path
      d="M15.2 19.6H10.4V35.2H15.2V19.6ZM12.8 11.8C11.2 11.8 10 13 10 14.6C10 16.2 11.2 17.4 12.8 17.4C14.4 17.4 15.6 16.2 15.6 14.6C15.6 13 14.4 11.8 12.8 11.8ZM38 26.2C38 21.4 35.4 19.2 31.8 19.2C29.1 19.2 27.6 20.7 26.9 21.9V19.6H22.2C22.3 21 22.2 35.2 22.2 35.2H26.9V26.6C26.9 26.1 27 25.6 27.2 25.3C27.6 24.4 28.5 23.4 30.1 23.4C32.2 23.4 33.2 24.9 33.2 27.1V35.2H38V26.2Z"
      fill="white"
    />
  </svg>
);

const ReactionIcons: React.FC<{ size?: number }> = ({ size = 22 }) => (
  <div style={{ display: 'flex', alignItems: 'center' }}>
    <div
      style={{
        width: size,
        height: size,
        borderRadius: '50%',
        background: '#1E73E8',
        border: '2px solid #F6F8FB',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 3,
      }}
    >
      <svg width={size * 0.56} height={size * 0.56} viewBox="0 0 24 24" fill="white">
        <path d="M2 20h4V9H2v11zm20-9.5c0-1.1-.9-2-2-2h-6.31l.95-4.57.03-.32c0-.41-.17-.79-.44-1.06L13.17 1 7.59 6.59C7.22 6.95 7 7.45 7 8v10c0 1.1.9 2 2 2h9c.83 0 1.54-.5 1.84-1.22l3.02-7.05c.09-.23.14-.47.14-.73v-.5z" />
      </svg>
    </div>
    <div
      style={{
        width: size,
        height: size,
        borderRadius: '50%',
        background: '#DF503C',
        border: '2px solid #F6F8FB',
        marginLeft: -5,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 2,
      }}
    >
      <svg width={size * 0.52} height={size * 0.52} viewBox="0 0 24 24" fill="white">
        <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z" />
      </svg>
    </div>
    <div
      style={{
        width: size,
        height: size,
        borderRadius: '50%',
        background: '#F5B841',
        border: '2px solid #F6F8FB',
        marginLeft: -5,
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1,
      }}
    >
      <svg width={size * 0.52} height={size * 0.52} viewBox="0 0 24 24" fill="#1C2430">
        <circle cx="9" cy="10" r="1.5" />
        <circle cx="15" cy="10" r="1.5" />
        <path d="M12 17.5c2.33 0 4.31-1.46 5.11-3.5H6.89c.8 2.04 2.78 3.5 5.11 3.5z" />
      </svg>
    </div>
  </div>
);

interface FeedCardProps {
  item: FeedCardItem;
  width: number;
  isHero?: boolean;
  useVideo?: boolean;
  frameOffset?: number;
}

export const SocialVideoCard: React.FC<FeedCardProps> = ({
  item,
  width,
  isHero = false,
  useVideo = true,
  frameOffset = 0,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const videoH = Math.round(width * 0.56);
  const pad = Math.round(width * 0.042);

  // Smooth animated playback progress bar
  const startPct = item.progressStart ?? 0.14;
  const progress = (startPct + ((frame + frameOffset) / (fps * 14))) % 0.88;
  const likesBase = item.likes ?? 642;
  const likesLive = isHero ? likesBase + Math.floor(frame / 28) : likesBase;

  // Glossy specular glass sheen moving gently across hero card
  const sheenPos = interpolate(frame, [0, 300], [-35, 135], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <div
      style={{
        width,
        borderRadius: Math.round(width * 0.042),
        background: isHero
          ? 'linear-gradient(160deg, #FFFFFF 0%, #EFF4FA 100%)'
          : 'linear-gradient(160deg, #E8EEF6 0%, #D9E2EE 100%)',
        padding: pad,
        boxShadow: isHero
          ? '0 40px 100px rgba(2, 10, 28, 0.72), 0 12px 30px rgba(10, 102, 194, 0.22), inset 0 1px 0 rgba(255,255,255,0.95)'
          : '0 22px 54px rgba(2, 10, 26, 0.52), inset 0 1px 0 rgba(255,255,255,0.55)',
        border: isHero ? '1.5px solid rgba(255,255,255,0.85)' : '1px solid rgba(255,255,255,0.28)',
        position: 'relative',
        overflow: 'hidden',
        fontFamily: FONT_STACK,
      }}
    >
      {/* Header row */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginBottom: Math.round(pad * 0.72),
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: Math.round(pad * 0.55) }}>
          <LinkedInBadge size={Math.round(width * 0.072)} />
          <div style={{ display: 'flex', flexDirection: 'column', gap: Math.round(width * 0.015) }}>
            <div
              style={{
                width: Math.round(width * 0.34),
                height: Math.round(width * 0.022),
                borderRadius: 99,
                background: '#B9C7D8',
              }}
            />
            <div
              style={{
                width: Math.round(width * 0.21),
                height: Math.round(width * 0.017),
                borderRadius: 99,
                background: '#CBD6E4',
              }}
            />
          </div>
        </div>
        <div style={{ display: 'flex', gap: Math.round(width * 0.01) }}>
          {[0, 1, 2].map((d) => (
            <div
              key={d}
              style={{
                width: Math.round(width * 0.013),
                height: Math.round(width * 0.013),
                borderRadius: '50%',
                background: '#8EA2BA',
              }}
            />
          ))}
        </div>
      </div>

      {/* Video viewport (Living Screen!) */}
      <div
        style={{
          width: '100%',
          height: videoH,
          borderRadius: Math.round(width * 0.022),
          overflow: 'hidden',
          position: 'relative',
          backgroundColor: '#0A1930',
        }}
      >
        {useVideo && item.video ? (
          <Loop durationInFrames={isHero ? 460 : 288}>
            <OffthreadVideo
              src={staticFile(item.video)}
              muted
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'cover',
              }}
            />
          </Loop>
        ) : item.image ? (
          <Img
            src={staticFile(item.image)}
            style={{
              width: '100%',
              height: '100%',
              objectFit: 'cover',
            }}
          />
        ) : null}

        {/* Subtle bottom control bar gradient */}
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            height: Math.round(videoH * 0.28),
            background: 'linear-gradient(180deg, transparent 0%, rgba(4, 12, 26, 0.78) 100%)',
            display: 'flex',
            alignItems: 'flex-end',
            padding: `${Math.round(pad * 0.55)}px ${Math.round(pad * 0.7)}px`,
            gap: Math.round(pad * 0.55),
          }}
        >
          {/* Pause / Play glyph */}
          {isHero ? (
            <div style={{ display: 'flex', gap: 4, alignItems: 'center', marginBottom: 1 }}>
              <div style={{ width: 5, height: 17, borderRadius: 1.5, background: '#FFFFFF' }} />
              <div style={{ width: 5, height: 17, borderRadius: 1.5, background: '#FFFFFF' }} />
            </div>
          ) : (
            <svg width={14} height={14} viewBox="0 0 16 16" fill="white" style={{ marginBottom: 1 }}>
              <path d="M3 2.5L13.5 8L3 13.5V2.5Z" />
            </svg>
          )}

          {/* Scrubber track */}
          <div
            style={{
              flex: 1,
              height: isHero ? 6 : 4,
              borderRadius: 99,
              background: 'rgba(255,255,255,0.34)',
              position: 'relative',
              marginBottom: isHero ? 5 : 4,
              overflow: 'hidden',
            }}
          >
            <div
              style={{
                width: `${Math.round(progress * 100)}%`,
                height: '100%',
                borderRadius: 99,
                background: isHero
                  ? 'linear-gradient(90deg, #FFFFFF 0%, #5AC8FA 100%)'
                  : 'rgba(255,255,255,0.88)',
              }}
            />
          </div>

          {/* Fullscreen brackets */}
          <svg
            width={isHero ? 18 : 13}
            height={isHero ? 18 : 13}
            viewBox="0 0 24 24"
            fill="none"
            stroke="white"
            strokeWidth="2.4"
            strokeLinecap="round"
            style={{ marginBottom: 1, opacity: 0.9 }}
          >
            <path d="M8 3H4v4M16 3h4v4M4 17v4h4M20 17v4h-4" />
          </svg>
        </div>
      </div>

      {/* Footer reaction & engagement row */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginTop: Math.round(pad * 0.65),
          color: '#1C2838',
          fontSize: isHero ? 19 : 12,
          fontWeight: 600,
          letterSpacing: '-0.01em',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: isHero ? 10 : 6 }}>
          <ReactionIcons size={isHero ? 26 : 16} />
          <span>{likesLive}</span>
        </div>
        <div style={{ color: '#465870', fontWeight: 500, fontSize: isHero ? 18 : 11 }}>
          {item.comments ?? 54} comments · {item.reposts ?? 26} reposts
        </div>
      </div>

      {/* Specular diagonal gloss pass on hero card */}
      {isHero ? (
        <div
          style={{
            position: 'absolute',
            inset: 0,
            background: `linear-gradient(115deg, transparent ${sheenPos - 14}%, rgba(255,255,255,0.22) ${sheenPos}%, transparent ${sheenPos + 14}%)`,
            pointerEvents: 'none',
          }}
        />
      ) : null}
    </div>
  );
};

interface PerspectiveFeedWallProps {
  cards: FeedCardItem[];
  heroCard: FeedCardItem;
  transparentBg?: boolean;
}

export const PerspectiveFeedWall: React.FC<PerspectiveFeedWallProps> = ({
  cards,
  heroCard,
  transparentBg = false,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // Gentle camera push over the whole wall
  const wallScale = interpolate(frame, [0, 480], [1.0, 1.06], {
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.quad),
  });

  // Hero card spring entrance (frame 16 -> ~75)
  const heroPop = spring({
    frame: Math.max(0, frame - 14),
    fps,
    config: { damping: 16, stiffness: 110, mass: 0.95 },
  });
  const heroTranslateY = interpolate(heroPop, [0, 1], [150, 0]);
  const heroTranslateX = interpolate(heroPop, [0, 1], [90, 0]);
  const heroScale = interpolate(heroPop, [0, 1], [0.84, 1.0]);
  const heroOpacity = interpolate(heroPop, [0, 0.35], [0, 1], { extrapolateRight: 'clamp' });
  const heroFloatY = Math.sin(frame * 0.042) * 7;
  const heroTiltY = -12 + Math.sin(frame * 0.024) * 2.2;
  const heroTiltX = 5 + Math.cos(frame * 0.02) * 1.4;

  // Build 4 staggered scrolling columns with enough rows (9) to never leave gaps at the bottom
  const columns = [
    { speed: 0.95, startY: -120, offset: 0, liveCol: false },
    { speed: 1.32, startY: -340, offset: 2, liveCol: true },
    { speed: 0.88, startY: -80, offset: 1, liveCol: true },
    { speed: 1.22, startY: -260, offset: 3, liveCol: true },
  ];

  return (
    <AbsoluteFill style={{ overflow: 'hidden' }}>
      {/* 3D perspective background scrolling wall of crisp Living Screen cards */}
      <AbsoluteFill
        style={{
          perspective: '1500px',
          perspectiveOrigin: '62% 48%',
          opacity: interpolate(frame, [0, 20], [0, 1], { extrapolateRight: 'clamp' }),
        }}
      >
        <div
          style={{
            position: 'absolute',
            left: '26%',
            top: '-22%',
            width: '92%',
            height: '155%',
            display: 'flex',
            gap: 34,
            transform: `scale(${wallScale}) rotateY(-21deg) rotateX(9deg) rotateZ(-5.5deg)`,
            transformStyle: 'preserve-3d',
            filter: 'blur(2.4px) brightness(0.75) saturate(0.95)',
          }}
        >
          {columns.map((col, colIdx) => {
            const scrollY = col.startY - frame * col.speed * 1.1;
            const colCards = Array.from({ length: 12 }, (_, rowIdx) => {
              const idx = (rowIdx + col.offset) % cards.length;
              return cards[idx];
            });
            return (
              <div
                key={colIdx}
                style={{
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 34,
                  transform: `translateY(${scrollY}px)`,
                }}
              >
                {colCards.map((c, rIdx) => {
                  const approxY = scrollY + rIdx * 340;
                  const isVisible = col.liveCol && approxY > -420 && approxY < 1380;
                  return (
                    <SocialVideoCard
                      key={`${colIdx}-${rIdx}-${c.id}`}
                      item={c}
                      width={370}
                      isHero={false}
                      useVideo={isVisible}
                      frameOffset={colIdx * 37 + rIdx * 23}
                    />
                  );
                })}
              </div>
            );
          })}
        </div>
      </AbsoluteFill>

      {/* Directional depth mask keeping left copy zone ultra-clean */}
      {!transparentBg ? (
        <AbsoluteFill
          style={{
            background:
              'linear-gradient(96deg, rgba(4,18,43,0.97) 0%, rgba(4,18,43,0.90) 34%, rgba(4,18,43,0.48) 54%, rgba(4,18,43,0.12) 78%, rgba(4,18,43,0.32) 100%)',
            pointerEvents: 'none',
          }}
        />
      ) : null}

      {/* Hero foreground floating LinkedIn video card (sharp focus + 1080p Living Screen) */}
      <div
        style={{
          position: 'absolute',
          right: 118,
          top: '50%',
          perspective: '1600px',
          transform: `translateY(calc(-50% + ${heroTranslateY + heroFloatY}px)) translateX(${heroTranslateX}px)`,
          opacity: heroOpacity,
        }}
      >
        <div
          style={{
            transform: `scale(${heroScale}) rotateY(${heroTiltY}deg) rotateX(${heroTiltX}deg) rotateZ(-2.2deg)`,
            transformStyle: 'preserve-3d',
          }}
        >
          <SocialVideoCard item={heroCard} width={760} isHero={true} />
        </div>
      </div>
    </AbsoluteFill>
  );
};
