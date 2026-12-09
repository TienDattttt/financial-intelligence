const RAW_AUDIT_CODE_RE = /^[A-Z0-9_\s-]+$/;

export const AUDIT_ACTION_LABELS_VI: Readonly<Record<string, string>> = {
  AUTH_REGISTER: "Đăng ký tài khoản mới",
  AUTH_REGISTER_RATE_LIMITED: "Đăng ký bị giới hạn tần suất",
  AUTH_REGISTER_CONFLICT: "Đăng ký trùng email đã tồn tại",
  AUTH_EMAIL_VERIFICATION_REQUESTED: "Yêu cầu gửi email xác thực",
  AUTH_EMAIL_VERIFY_RATE_LIMITED: "Xác thực email bị giới hạn tần suất",
  AUTH_EMAIL_VERIFIED: "Xác thực địa chỉ email tài khoản",
  AUTH_GOOGLE_LOGIN_SUCCESS: "Đăng nhập bằng tài khoản Google",
  AUTH_GOOGLE_LOGIN_DENIED: "Từ chối đăng nhập tài khoản Google",
  AUTH_MOBILE_GOOGLE_EXCHANGE_SUCCESS: "Đăng nhập di động bằng Google",
  AUTH_LOGIN: "Đăng nhập phiên Web",
  AUTH_LOGIN_SUCCESS: "Đăng nhập phiên Web thành công",
  AUTH_LOGIN_FAILED: "Đăng nhập thất bại",
  AUTH_LOGIN_LOCKED: "Tài khoản tạm khóa do đăng nhập sai",
  AUTH_LOGIN_RATE_LIMITED: "Đăng nhập bị giới hạn tần suất",
  AUTH_MOBILE_LOGIN: "Đăng nhập ứng dụng di động",
  AUTH_MOBILE_LOGIN_SUCCESS: "Đăng nhập ứng dụng di động thành công",
  AUTH_MOBILE_REFRESH: "Gia hạn phiên di động",
  AUTH_MOBILE_TOKEN_REUSE_REVOKED: "Thu hồi phiên do phát hiện truy cập bất thường",
  AUTH_LOGOUT: "Đăng xuất thiết bị",
  AUTH_LOGOUT_ALL: "Đăng xuất tất cả thiết bị",
  AUTH_SESSION_REVOKED: "Thu hồi phiên đăng nhập",
  AUTH_PASSWORD_CHANGE: "Đổi mật khẩu tài khoản",
  AUTH_PASSWORD_RESET_REQUEST: "Yêu cầu đặt lại mật khẩu",
  AUTH_PASSWORD_RESET_RATE_LIMITED: "Đặt lại mật khẩu bị giới hạn tần suất",
  AUTH_PASSWORD_RESET_CONFIRM: "Xác nhận đặt lại mật khẩu",
  AUTH_PROFILE_UPDATED: "Cập nhật hồ sơ tài khoản",
  AUTH_CONSENT_UPDATED: "Cập nhật đồng thuận PDPL",
  AUTH_ACCOUNT_DELETE_DENIED: "Từ chối xóa tài khoản",
  AUTH_ACCOUNT_DELETED: "Xóa tài khoản & ẩn danh dữ liệu",

  PDPL_DATA_EXPORT: "Xuất dữ liệu cá nhân PDPL (JSON)",

  PRIVATE_CREDIT_SCORE: "Chấm điểm doanh nghiệp chưa niêm yết",
  PRIVATE_CREDIT_DOSSIER_SCORED: "Chấm điểm hồ sơ doanh nghiệp chưa niêm yết",
  PRIVATE_CREDIT_DOSSIER_PARSED: "Phân tích hồ sơ BCTC chưa niêm yết",
  PRIVATE_CREDIT_DOSSIER_DELETED: "Xóa hồ sơ doanh nghiệp chưa niêm yết",

  WORKSPACE_WATCHLIST_CREATE: "Tạo danh sách theo dõi",
  WORKSPACE_WATCHLIST_RENAME: "Đổi tên danh sách theo dõi",
  WORKSPACE_WATCHLIST_DELETE: "Xóa danh sách theo dõi",
  WORKSPACE_WATCHLIST_ITEM_ADD: "Thêm mã vào danh sách theo dõi",
  WORKSPACE_WATCHLIST_ITEM_REMOVE: "Xóa mã khỏi danh sách theo dõi",
  WORKSPACE_WATCHLIST_IMPORT: "Đồng bộ danh sách theo dõi từ thiết bị",
  WORKSPACE_NOTE_CREATE: "Tạo ghi chú phân tích",
  WORKSPACE_NOTE_UPDATE: "Cập nhật ghi chú phân tích",
  WORKSPACE_NOTE_DELETE: "Xóa ghi chú phân tích",
  WORKSPACE_SAVED_SCREEN_UPSERT: "Lưu bộ lọc sàng lọc",
  WORKSPACE_SAVED_SCREEN_DELETE: "Xóa bộ lọc sàng lọc",

  ALERT_SUBSCRIPTION_UPDATED: "Cập nhật cấu hình kênh cảnh báo",
  ALERT_PUSH_DEVICE_REGISTERED: "Đăng ký thiết bị nhận thông báo đẩy",
  ALERT_PUSH_DEVICE_DEACTIVATED: "Tạm ngưng thiết bị nhận thông báo đẩy",
  ALERT_PUSH_DEVICE_DETACHED: "Hủy liên kết thiết bị nhận thông báo đẩy",

  API_KEY_CREATED: "Tạo khóa API tích hợp Open API",
  API_KEY_ROTATED: "Xoay vòng khóa API tích hợp",
  API_KEY_REVOKED: "Thu hồi khóa API tích hợp",
  B2B_API_KEY_CREATED: "Tạo khóa API tích hợp Open API",
  B2B_API_KEY_ROTATED: "Xoay vòng khóa API tích hợp",
  B2B_API_KEY_REVOKED: "Thu hồi khóa API tích hợp",

  B2B_WEBHOOK_CREATED: "Đăng ký Webhook cảnh báo",
  B2B_WEBHOOK_UPDATED: "Cập nhật cấu hình Webhook",
  B2B_WEBHOOK_REACTIVATED: "Kích hoạt lại Webhook",
  B2B_WEBHOOK_DELETED: "Xóa Webhook cảnh báo",
  B2B_WEBHOOK_TESTED: "Kiểm thử gửi Webhook",

  AGENT_INVESTIGATION_CREATED: "Khởi tạo phiên điều tra Forensic",
  AGENT_INVESTIGATION_RESUMED: "Tiếp tục phiên điều tra Forensic sau rà soát",
  AGENT_INVESTIGATION_CANCELLED: "Hủy phiên điều tra Forensic",
  AGENT_ESCALATION_UPDATED: "Cập nhật trạng thái chuyển cấp điều tra",

  OPS_QA_SYNC: "Đồng bộ hàng đợi QA",
  OPS_QA_ASSIGN: "Nhận xử lý phiếu QA",
  OPS_QA_TICKET_ASSIGN: "Nhận xử lý phiếu QA",
  OPS_QA_TICKET_ASSIGNED: "Nhận xử lý phiếu kiểm định QA",
  OPS_QA_REVISION: "Gửi bản chỉnh sửa QA",
  OPS_QA_TICKET_REVISION: "Gửi bản chỉnh sửa QA",
  OPS_QA_REVISION_SUBMITTED: "Gửi bản chỉnh sửa hồ sơ QA",
  OPS_QA_DECISION: "Phê duyệt quyết định QA",
  OPS_QA_TICKET_DECISION: "Phê duyệt quyết định QA",
  OPS_ISSUER_SYNC_REQUEST: "Yêu cầu đồng bộ vòng đời tổ chức",
  OPS_ISSUER_SYNC_REQUESTED: "Ghi nhận yêu cầu đồng bộ vòng đời tổ chức",

  HITL_FEEDBACK_SUBMITTED: "Gửi phản hồi thẩm định chuyên gia",
};

export const AUDIT_OUTCOME_LABELS_VI: Readonly<Record<string, string>> = {
  SUCCESS: "Thành công",
  DENIED: "Bị từ chối",
  FAILURE: "Thất bại",
  FAILED: "Thất bại",
  BLOCKED: "Bị chặn",
  RATE_LIMITED: "Giới hạn tần suất",
};

export function formatAuditActionLabelVi(
  action: string | null | undefined,
  fallback = "Thao tác tài khoản",
): string {
  if (!action || typeof action !== "string") {
    return fallback;
  }
  const trimmed = action.trim();
  if (!trimmed) {
    return fallback;
  }
  const upper = trimmed.toUpperCase();
  const mapped = AUDIT_ACTION_LABELS_VI[trimmed] ?? AUDIT_ACTION_LABELS_VI[upper];
  if (mapped) {
    return mapped;
  }
  if (RAW_AUDIT_CODE_RE.test(upper)) {
    return fallback;
  }
  return trimmed;
}

export function formatAuditOutcomeLabelVi(
  outcome: string | null | undefined,
  fallback = "Đã ghi nhận",
): string {
  if (!outcome || typeof outcome !== "string") {
    return fallback;
  }
  const upper = outcome.trim().toUpperCase();
  if (!upper) {
    return fallback;
  }
  const mapped = AUDIT_OUTCOME_LABELS_VI[upper];
  if (mapped) {
    return mapped;
  }
  if (RAW_AUDIT_CODE_RE.test(upper)) {
    return fallback;
  }
  return outcome.trim();
}
