export interface FeedCardItem {
  id: string;
  image?: string;
  video?: string;
  likes?: number;
  comments?: number;
  reposts?: number;
  progressStart?: number;
  isHero?: boolean;
}

export interface PersonaNode {
  id: string;
  x: number; // 0..1 normalized inside cluster box
  y: number; // 0..1 normalized inside cluster box
  radius: number; // px radius at 1080p
  image: string;
  video?: string;
  isTarget?: boolean;
  igniteAtFrame?: number;
  roleLabel?: string;
  orbitPhase?: number;
}

export interface SignalBeam {
  id: string;
  from: [number, number]; // px in 1920x1080 canvas
  cp1: [number, number];
  cp2: [number, number];
  to: [number, number];
  startFrame: number;
  arriveFrame: number;
}

export interface CopyBlock {
  stat?: string;
  statAccentColor?: string;
  eyebrow?: string;
  headline: string;
  subcopy?: string;
  align?: 'left' | 'right';
  maxWidth?: number;
  top?: number;
  left?: number;
}

export interface SfxCue {
  name: string;
  file: string;
  frame: number;
  volume?: number;
}

export interface SceneWallConfig {
  durationInFrames: number;
  backdropVideo?: string;
  cards: FeedCardItem[];
  heroCard: FeedCardItem;
  copy: CopyBlock;
}

export interface SceneClusterConfig {
  durationInFrames: number;
  backdropVideo?: string;
  clusterCenter: [number, number];
  clusterRadius: number;
  hubPosition: [number, number];
  nodes: PersonaNode[];
  beams: SignalBeam[];
  copy: CopyBlock;
}

export type MainReelProps = {
  fps: number;
  durationInFrames: number;
  showText: boolean;
  transparentBg?: boolean;
  brand?: {
    bgDark: string;
    bgDeep: string;
    accentBlue: string;
    accentCyan: string;
    accentHighlight: string;
  };
  wallScene: SceneWallConfig;
  clusterScene: SceneClusterConfig;
  music?: {
    file: string;
    volume?: number;
  };
  sfxCues?: SfxCue[];
};
