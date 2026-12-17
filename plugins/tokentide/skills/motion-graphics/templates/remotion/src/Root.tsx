import React from 'react';
import {
  AbsoluteFill,
  Composition,
  Easing,
  Sequence,
  interpolate,
  useCurrentFrame,
} from 'remotion';
import { AmbientBackdrop } from './primitives/AmbientBackdrop';
import { EditableCopyOverlay } from './primitives/EditableCopyOverlay';
import { PersonaCluster } from './primitives/PersonaCluster';
import { PerspectiveFeedWall } from './primitives/PerspectiveFeedWall';
import { SignalPathNetwork } from './primitives/SignalPathNetwork';
import { DEFAULT_BRAND } from './theme';
import { MainReelProps } from './types';

export const SceneWallComposition: React.FC<MainReelProps> = ({
  showText,
  transparentBg = false,
  brand = DEFAULT_BRAND,
  wallScene,
}) => {
  return (
    <AbsoluteFill>
      <AmbientBackdrop
        backdropVideo={wallScene.backdropVideo}
        transparentBg={transparentBg}
        bgDark={brand.bgDark}
        bgDeep={brand.bgDeep}
        accentBlue={brand.accentBlue}
        leftVignette={true}
      />
      <PerspectiveFeedWall
        cards={wallScene.cards}
        heroCard={wallScene.heroCard}
        transparentBg={transparentBg}
      />
      <EditableCopyOverlay showText={showText} copy={wallScene.copy} enterFrame={12} />
    </AbsoluteFill>
  );
};

export const SceneClusterComposition: React.FC<MainReelProps> = ({
  showText,
  transparentBg = false,
  brand = DEFAULT_BRAND,
  clusterScene,
}) => {
  return (
    <AbsoluteFill>
      <AmbientBackdrop
        backdropVideo={clusterScene.backdropVideo}
        transparentBg={transparentBg}
        bgDark={brand.bgDark}
        bgDeep={brand.bgDeep}
        accentBlue={brand.accentBlue}
        leftVignette={false}
      />
      <SignalPathNetwork
        hubPosition={clusterScene.hubPosition}
        beams={clusterScene.beams}
        accentCyan={brand.accentCyan}
      />
      <PersonaCluster
        center={clusterScene.clusterCenter}
        radius={clusterScene.clusterRadius}
        nodes={clusterScene.nodes}
        showRoleLabels={showText}
        accentCyan={brand.accentCyan}
      />
      <EditableCopyOverlay showText={showText} copy={clusterScene.copy} enterFrame={10} />
    </AbsoluteFill>
  );
};

export const MainReelComposition: React.FC<MainReelProps> = (props) => {
  const frame = useCurrentFrame();
  const s1Len = props.wallScene.durationInFrames;
  const overlap = 24; // 0.4s smooth cinema crossfade at 60fps
  const s2Start = s1Len - overlap;

  const s1FadeOut = interpolate(frame, [s2Start, s1Len], [1, 0], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.cubic),
  });
  const s2FadeIn = interpolate(frame, [s2Start, s1Len], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.inOut(Easing.cubic),
  });

  return (
    <AbsoluteFill style={{ backgroundColor: props.transparentBg ? 'transparent' : (props.brand?.bgDark ?? DEFAULT_BRAND.bgDark) }}>
      <Sequence from={0} durationInFrames={s1Len}>
        <AbsoluteFill style={{ opacity: s1FadeOut }}>
          <SceneWallComposition {...props} />
        </AbsoluteFill>
      </Sequence>
      <Sequence from={s2Start} durationInFrames={props.clusterScene.durationInFrames}>
        <AbsoluteFill style={{ opacity: s2FadeIn }}>
          <SceneClusterComposition {...props} />
        </AbsoluteFill>
      </Sequence>
    </AbsoluteFill>
  );
};

const EMPTY_PROPS: MainReelProps = {
  fps: 60,
  durationInFrames: 876,
  showText: false,
  transparentBg: false,
  brand: DEFAULT_BRAND,
  wallScene: {
    durationInFrames: 450,
    cards: [{ id: 'placeholder', likes: 642, comments: 54, reposts: 26 }],
    heroCard: { id: 'hero', likes: 642, comments: 54, reposts: 26 },
    copy: { stat: '81%', headline: 'of B2B CMOs agree that video campaigns accelerate sales cycles.' },
  },
  clusterScene: {
    durationInFrames: 450,
    clusterCenter: [1480, 540],
    clusterRadius: 345,
    hubPosition: [265, 720],
    nodes: [],
    beams: [],
    copy: { headline: 'Reach your buyers,\nnot a demographic.', subcopy: '130M+ decision makers on LinkedIn.' },
  },
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition<any, MainReelProps>
        id="MainReel"
        component={MainReelComposition}
        durationInFrames={876}
        fps={60}
        width={1920}
        height={1080}
        defaultProps={EMPTY_PROPS}
        calculateMetadata={({ props }) => ({
          durationInFrames: props.durationInFrames,
          fps: props.fps,
        })}
      />
      <Composition<any, MainReelProps>
        id="SceneWall"
        component={SceneWallComposition}
        durationInFrames={450}
        fps={60}
        width={1920}
        height={1080}
        defaultProps={EMPTY_PROPS}
        calculateMetadata={({ props }) => ({
          durationInFrames: props.wallScene.durationInFrames,
          fps: props.fps,
        })}
      />
      <Composition<any, MainReelProps>
        id="SceneCluster"
        component={SceneClusterComposition}
        durationInFrames={450}
        fps={60}
        width={1920}
        height={1080}
        defaultProps={EMPTY_PROPS}
        calculateMetadata={({ props }) => ({
          durationInFrames: props.clusterScene.durationInFrames,
          fps: props.fps,
        })}
      />
    </>
  );
};
