import { useStore } from '../state/store.jsx';
import { Icon } from './Icon.jsx';

/** Real avatar (user's photo, cropped to the head) or initial; guests get a generic icon. */
export function Avatar({ size = 36 }) {
  const { state } = useStore();
  const cls = `avatar ${size === 52 ? 'avatar--52' : ''}`;
  if (!state.user) return <span className={cls} style={{ background: 'var(--glass-dark)', color: 'var(--text)', boxShadow: 'var(--glass-dark-shadow)' }}><Icon name="user" size={size === 52 ? 22 : 17} /></span>;
  if (state.photo?.url) return <span className={cls}><img src={state.photo.url} alt="" style={{ objectPosition: '50% 4%', transform: 'scale(2.6)', transformOrigin: '50% 6%' }} /></span>;
  const initial = (state.user.name || '').trim()[0];
  return <span className={cls}>{initial ? initial.toUpperCase() : <Icon name="user" size={17} />}</span>;
}
