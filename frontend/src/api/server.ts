import type { Api } from './client';
import { proctorCloud, proctorHome } from './proctorHome';
import { loadProctorWorkspace, saveServerRoom, serviceLogout, serviceMe } from './service';
import { ApiError } from './types';

const NOT_YET = '아직 서버와 연동되지 않은 기능이에요';
const notYet = async (): Promise<never> => { throw new ApiError(501, NOT_YET); };
/** 실시간 구독형은 바로 Unsubscribe 를 돌려줘야 해서 동기로 던진다. 화면은 try 로 감싸 오류를 보여 준다 */
const notYetLive = (): never => { throw new ApiError(501, NOT_YET); };

/**
 * VITE_USE_MOCK=false 일 때의 api. 서버(service-api, api/service.ts)에 대응 API가 있는 것만 잇고, 나머지는 501 로 막는다.
 * 로그인은 app/auth.tsx 가 service.ts 로 직접 하고, 배치 편집·센서 화면은 서버 계정이면 service.ts 를 직접 부른다.
 */
export const serverApi: Api = {
  login: notYet,
  logout: async () => serviceLogout(),
  me: () => serviceMe(),
  updateMe: notYet,
  accessCode: notYet,
  loginHistory: notYet,
  requestCodeReissue: notYet,

  getHome: () => proctorHome(),
  importScanLayout: async (input) => {
    await saveServerRoom(input);
    const { layout } = await loadProctorWorkspace();
    if (!layout) throw new ApiError(409, '저장한 배치를 서버에서 다시 읽지 못했어요');
    return layout;
  },
  getLayout: notYet,
  getRoomCloud: () => proctorCloud(),
  saveLayout: notYet,

  listSensors: notYet,
  reconnectSensor: notYet,
  excludeSensor: notYet,
  subscribeSensors: notYetLive,
  savePlacement: notYet,

  getBaseline: notYet,
  startBaseline: notYetLive,
  allowDevice: notYet,
  completeBaseline: notYet,
  startDetectionTest: notYetLive,
};
