import React, { useCallback, useMemo, useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { useRouter, type Href } from "expo-router";

import {
  buildScreenerHrefFromSavedScreen,
  summarizeSavedScreenFilters,
  useCreateNoteMutation,
  useDeleteNoteMutation,
  useDeleteSavedScreenMutation,
  useNotesQuery,
  useSavedScreensQuery,
  useUpdateNoteMutation,
  type AnalystNoteItem,
  type SavedScreenItem,
} from "@/api/queries/workspace";
import { ApiError } from "@/api/client";
import { sanitizeClientError } from "@/api/sanitizer";
import { sanitizeTextVi } from "@/compliance/legal";
import {
  Button,
  ChevronRightIcon,
  DestructiveConfirmDialog,
  EmptyState,
  ErrorRetry,
  FormField,
  ScrollablePillTabs,
  SkeletonShimmer,
  useToast,
  type TabOption,
} from "@/components";
import { useTheme } from "@/theme/theme-context";
import { TABULAR_NUMS_STYLE, formatDateVi } from "@/utils/format-vn";
import {
  triggerDestructiveWarningHaptic,
  triggerErrorHaptic,
  triggerPrimaryActionHaptic,
} from "@/utils/haptics";

export interface NotesAndScreensSectionProps {
  readonly availableTickers: readonly string[];
  readonly selectedTicker: string | null;
  readonly onSelectTicker: (ticker: string) => void;
}

export function NotesAndScreensSection({
  availableTickers,
  selectedTicker,
  onSelectTicker,
}: NotesAndScreensSectionProps): React.ReactElement {
  const router = useRouter();
  const { colors, radius, spacing, typography } = useTheme();
  const { showToast } = useToast();

  const activeTicker = useMemo(() => {
    if (selectedTicker && availableTickers.includes(selectedTicker)) {
      return selectedTicker;
    }
    return selectedTicker ?? availableTickers[0] ?? null;
  }, [availableTickers, selectedTicker]);

  const tickerTabs = useMemo<readonly TabOption<string>[]>(
    () =>
      availableTickers.map((t) => ({
        key: t,
        label: t,
        testID: `s16-note-ticker-tab-${t}`,
      })),
    [availableTickers],
  );

  const notesQuery = useNotesQuery(activeTicker);
  const createNoteMutation = useCreateNoteMutation();
  const updateNoteMutation = useUpdateNoteMutation();
  const deleteNoteMutation = useDeleteNoteMutation();

  const savedScreensQuery = useSavedScreensQuery();
  const deleteSavedScreenMutation = useDeleteSavedScreenMutation();

  const [newTitle, setNewTitle] = useState("");
  const [newPeriodDate, setNewPeriodDate] = useState("");
  const [newContent, setNewContent] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);

  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [editTitleDraft, setEditTitleDraft] = useState("");
  const [editPeriodDraft, setEditPeriodDraft] = useState("");
  const [editContentDraft, setEditContentDraft] = useState("");
  const [editError, setEditError] = useState<string | null>(null);

  const [pendingDeleteNote, setPendingDeleteNote] = useState<AnalystNoteItem | null>(null);
  const [pendingDeleteScreen, setPendingDeleteScreen] = useState<SavedScreenItem | null>(null);
  const [deleteDialogError, setDeleteDialogError] = useState<string | null>(null);

  const handleCreateNote = useCallback(async () => {
    if (!activeTicker || createNoteMutation.isPending) return;
    const trimmedContent = newContent.trim();
    if (!trimmedContent) {
      void triggerErrorHaptic();
      setCreateError("Vui lòng nhập nội dung ghi chú phân tích.");
      return;
    }
    const trimmedPeriod = newPeriodDate.trim();
    if (trimmedPeriod && !/^\d{4}-\d{2}-\d{2}$/.test(trimmedPeriod)) {
      void triggerErrorHaptic();
      setCreateError("Mốc kỳ BCTC cần theo định dạng YYYY-MM-DD (VD: 2026-03-31).");
      return;
    }

    setCreateError(null);
    try {
      await createNoteMutation.mutateAsync({
        ticker: activeTicker,
        payload: {
          title: newTitle.trim(),
          content: trimmedContent,
          period_end_date: trimmedPeriod || null,
        },
      });
      setNewTitle("");
      setNewPeriodDate("");
      setNewContent("");
      void triggerPrimaryActionHaptic();
      showToast(`Đã lưu ghi chú cho ${activeTicker}.`, "success");
    } catch (err) {
      void triggerErrorHaptic();
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setCreateError(msg);
    }
  }, [activeTicker, createNoteMutation, newContent, newPeriodDate, newTitle, showToast]);

  const handleStartEditNote = useCallback((note: AnalystNoteItem) => {
    setEditingNoteId(note.note_id);
    setEditTitleDraft(note.title);
    setEditPeriodDraft(note.period_end_date ?? "");
    setEditContentDraft(note.content);
    setEditError(null);
  }, []);

  const handleSaveEditNote = useCallback(
    async (note: AnalystNoteItem) => {
      if (updateNoteMutation.isPending) return;
      const trimmedContent = editContentDraft.trim();
      if (!trimmedContent) {
        void triggerErrorHaptic();
        setEditError("Nội dung ghi chú không được để trống.");
        return;
      }
      const trimmedPeriod = editPeriodDraft.trim();
      if (trimmedPeriod && !/^\d{4}-\d{2}-\d{2}$/.test(trimmedPeriod)) {
        void triggerErrorHaptic();
        setEditError("Mốc kỳ BCTC cần theo định dạng YYYY-MM-DD.");
        return;
      }
      setEditError(null);
      try {
        await updateNoteMutation.mutateAsync({
          ticker: note.ticker,
          noteId: note.note_id,
          payload: {
            title: editTitleDraft.trim(),
            content: trimmedContent,
            period_end_date: trimmedPeriod || null,
            clear_period_end_date: !trimmedPeriod && Boolean(note.period_end_date),
          },
        });
        setEditingNoteId(null);
        void triggerPrimaryActionHaptic();
        showToast("Đã cập nhật ghi chú.", "success");
      } catch (err) {
        void triggerErrorHaptic();
        const msg =
          err instanceof ApiError
            ? err.message
            : sanitizeClientError(err instanceof Error ? err.message : "", 0);
        setEditError(msg);
      }
    },
    [editContentDraft, editPeriodDraft, editTitleDraft, showToast, updateNoteMutation],
  );

  const handleConfirmDeleteNote = useCallback(async () => {
    if (!pendingDeleteNote || deleteNoteMutation.isPending) return;
    setDeleteDialogError(null);
    try {
      await deleteNoteMutation.mutateAsync({
        ticker: pendingDeleteNote.ticker,
        noteId: pendingDeleteNote.note_id,
      });
      setPendingDeleteNote(null);
      void triggerDestructiveWarningHaptic();
      showToast("Đã xóa ghi chú.", "info");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setDeleteDialogError(msg);
    }
  }, [deleteNoteMutation, pendingDeleteNote, showToast]);

  const handleConfirmDeleteScreen = useCallback(async () => {
    if (!pendingDeleteScreen || deleteSavedScreenMutation.isPending) return;
    setDeleteDialogError(null);
    try {
      await deleteSavedScreenMutation.mutateAsync(pendingDeleteScreen.screen_id);
      setPendingDeleteScreen(null);
      void triggerDestructiveWarningHaptic();
      showToast("Đã xóa bộ lọc đã lưu.", "info");
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : sanitizeClientError(err instanceof Error ? err.message : "", 0);
      setDeleteDialogError(msg);
    }
  }, [deleteSavedScreenMutation, pendingDeleteScreen, showToast]);

  const notes = notesQuery.data?.notes ?? [];
  const savedScreens = savedScreensQuery.data?.screens ?? [];

  return (
    <View style={{ gap: spacing[3] }}>
      <View
        testID="s16-notes-section"
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <View style={styles.sectionHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            Ghi chú phân tích
          </Text>
          {activeTicker ? (
            <Text
              style={[
                TABULAR_NUMS_STYLE,
                {
                  color: colors.brand.accentInk,
                  fontFamily: typography.fontFamily.monoPrimary,
                  fontSize: typography.scale.label.fontSize,
                  fontWeight: "700",
                },
              ]}
            >
              {`${activeTicker} · ${notes.length}`}
            </Text>
          ) : null}
        </View>

        {tickerTabs.length > 0 && activeTicker ? (
          <ScrollablePillTabs
            testID="s16-notes-ticker-tabs"
            options={tickerTabs}
            value={activeTicker}
            onChange={onSelectTicker}
          />
        ) : null}

        {!activeTicker ? (
          <EmptyState
            testID="s16-notes-no-ticker"
            title="Chọn hoặc thêm mã để ghi chú"
            description="Thêm mã doanh nghiệp vào danh sách theo dõi phía trên để tạo và quản lý ghi chú phân tích cá nhân."
          />
        ) : (
          <>
            <View
              testID="s16-note-create-form"
              style={[
                styles.formBox,
                {
                  backgroundColor: colors.surface.surfaceMuted,
                  borderColor: colors.border.default,
                  borderRadius: radius.md,
                  padding: spacing[3],
                  gap: spacing[2],
                },
              ]}
            >
              <FormField
                testID="s16-note-title-input"
                label={`Tiêu đề (${activeTicker})`}
                value={newTitle}
                onChangeText={setNewTitle}
                placeholder="VD: Đánh giá dòng tiền Q1/2026"
                maxLength={120}
              />

              <FormField
                testID="s16-note-period-input"
                label="Mốc kỳ BCTC (tùy chọn)"
                value={newPeriodDate}
                onChangeText={(next) => {
                  setNewPeriodDate(next);
                  if (createError) setCreateError(null);
                }}
                placeholder="YYYY-MM-DD (VD: 2026-03-31)"
                monospace
                maxLength={10}
              />

              <View style={{ gap: spacing["1_5"] }}>
                <Text
                  style={{
                    color: colors.ink.primary,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.label.fontSize,
                    lineHeight: typography.scale.label.lineHeight,
                    fontWeight: "600",
                  }}
                >
                  Nội dung ghi chú
                </Text>
                <TextInput
                  testID="s16-note-content-input"
                  value={newContent}
                  onChangeText={(next) => {
                    setNewContent(next);
                    if (createError) setCreateError(null);
                  }}
                  placeholder="Nhập nhận định phân tích định lượng..."
                  placeholderTextColor={colors.ink.subtle}
                  multiline
                  numberOfLines={3}
                  textAlignVertical="top"
                  style={[
                    styles.multilineInput,
                    {
                      backgroundColor: colors.surface.surface,
                      borderColor: createError ? colors.risk.high : colors.border.strong,
                      borderRadius: radius.md,
                      color: colors.ink.primary,
                      fontFamily: typography.fontFamily.sansPrimary,
                      fontSize: typography.scale.bodyCompact.fontSize,
                      lineHeight: typography.scale.bodyCompact.lineHeight,
                      padding: spacing["2_5"],
                    },
                  ]}
                />
              </View>

              {createError ? (
                <Text
                  accessibilityLiveRegion="polite"
                  style={{
                    color: colors.risk.high,
                    fontFamily: typography.fontFamily.sansPrimary,
                    fontSize: typography.scale.caption.fontSize,
                  }}
                >
                  {createError}
                </Text>
              ) : null}

              <Button
                testID="s16-note-create-btn"
                title="Lưu ghi chú"
                variant="primary"
                size="sm"
                loading={createNoteMutation.isPending}
                onPress={() => {
                  void handleCreateNote();
                }}
              />
            </View>

            {notesQuery.isLoading && !notesQuery.data ? (
              <View style={{ gap: spacing[2] }}>
                <SkeletonShimmer height={76} />
                <SkeletonShimmer height={76} />
              </View>
            ) : notesQuery.error && !notesQuery.data ? (
              <ErrorRetry
                message={sanitizeClientError(notesQuery.error.message, 0)}
                onRetry={() => {
                  void notesQuery.refetch();
                }}
              />
            ) : notes.length === 0 ? (
              <EmptyState
                testID="s16-notes-empty"
                title={`Chưa có ghi chú cho ${activeTicker}`}
                description="Tạo ghi chú đầu tiên ở biểu mẫu phía trên để đồng bộ trên tài khoản Cloud."
              />
            ) : (
              <View style={{ gap: spacing[2] }}>
                {notes.map((note) => {
                  const isEditing = editingNoteId === note.note_id;
                  return (
                    <View
                      key={note.note_id}
                      testID={`s16-note-card-${note.note_id}`}
                      style={[
                        styles.noteCard,
                        {
                          backgroundColor: colors.surface.surfaceMuted,
                          borderColor: colors.border.default,
                          borderRadius: radius.md,
                          padding: spacing[3],
                          gap: spacing[2],
                        },
                      ]}
                    >
                      {isEditing ? (
                        <View style={{ gap: spacing[2] }}>
                          <TextInput
                            testID={`s16-note-edit-title-${note.note_id}`}
                            value={editTitleDraft}
                            onChangeText={setEditTitleDraft}
                            placeholder="Tiêu đề ghi chú"
                            placeholderTextColor={colors.ink.subtle}
                            maxLength={120}
                            style={[
                              styles.singleLineEditInput,
                              {
                                backgroundColor: colors.surface.surface,
                                borderColor: colors.border.strong,
                                borderRadius: radius.md,
                                color: colors.ink.primary,
                                fontFamily: typography.fontFamily.sansPrimary,
                                fontSize: typography.scale.bodyCompact.fontSize,
                                paddingHorizontal: spacing["2_5"],
                              },
                            ]}
                          />
                          <TextInput
                            testID={`s16-note-edit-period-${note.note_id}`}
                            value={editPeriodDraft}
                            onChangeText={(next) => {
                              setEditPeriodDraft(next);
                              if (editError) setEditError(null);
                            }}
                            placeholder="Mốc kỳ BCTC (YYYY-MM-DD, tùy chọn)"
                            placeholderTextColor={colors.ink.subtle}
                            maxLength={10}
                            style={[
                              styles.singleLineEditInput,
                              TABULAR_NUMS_STYLE,
                              {
                                backgroundColor: colors.surface.surface,
                                borderColor: colors.border.strong,
                                borderRadius: radius.md,
                                color: colors.ink.primary,
                                fontFamily: typography.fontFamily.monoPrimary,
                                fontSize: typography.scale.caption.fontSize,
                                paddingHorizontal: spacing["2_5"],
                              },
                            ]}
                          />
                          <TextInput
                            testID={`s16-note-edit-content-${note.note_id}`}
                            value={editContentDraft}
                            onChangeText={(next) => {
                              setEditContentDraft(next);
                              if (editError) setEditError(null);
                            }}
                            multiline
                            numberOfLines={3}
                            textAlignVertical="top"
                            style={[
                              styles.multilineInput,
                              {
                                backgroundColor: colors.surface.surface,
                                borderColor: editError ? colors.risk.high : colors.border.strong,
                                borderRadius: radius.md,
                                color: colors.ink.primary,
                                fontFamily: typography.fontFamily.sansPrimary,
                                fontSize: typography.scale.bodyCompact.fontSize,
                                padding: spacing["2_5"],
                              },
                            ]}
                          />
                          {editError ? (
                            <Text
                              style={{
                                color: colors.risk.high,
                                fontFamily: typography.fontFamily.sansPrimary,
                                fontSize: typography.scale.caption.fontSize,
                              }}
                            >
                              {editError}
                            </Text>
                          ) : null}
                          <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                            <Button
                              testID={`s16-note-save-${note.note_id}`}
                              title="Lưu"
                              variant="primary"
                              size="sm"
                              loading={updateNoteMutation.isPending}
                              onPress={() => {
                                void handleSaveEditNote(note);
                              }}
                            />
                            <Button
                              testID={`s16-note-cancel-${note.note_id}`}
                              title="Hủy"
                              variant="ghost"
                              size="sm"
                              disabled={updateNoteMutation.isPending}
                              onPress={() => {
                                setEditingNoteId(null);
                                setEditError(null);
                              }}
                            />
                          </View>
                        </View>
                      ) : (
                        <>
                          <View style={styles.noteHeaderRow}>
                            <Text
                              style={{
                                color: colors.ink.primary,
                                fontFamily: typography.fontFamily.sansPrimary,
                                fontSize: typography.scale.bodyCompact.fontSize,
                                fontWeight: "700",
                                flex: 1,
                              }}
                            >
                              {sanitizeTextVi(note.title, "Ghi chú phân tích")}
                            </Text>
                            <Text
                              style={[
                                TABULAR_NUMS_STYLE,
                                {
                                  color: colors.ink.subtle,
                                  fontFamily: typography.fontFamily.monoPrimary,
                                  fontSize: typography.scale.caption.fontSize,
                                },
                              ]}
                            >
                              {formatDateVi(note.updated_at)}
                            </Text>
                          </View>
                          {note.period_end_date ? (
                            <Text
                              testID={`s16-note-period-badge-${note.note_id}`}
                              style={[
                                TABULAR_NUMS_STYLE,
                                {
                                  color: colors.brand.accentInk,
                                  fontFamily: typography.fontFamily.monoPrimary,
                                  fontSize: typography.scale.caption.fontSize,
                                  fontWeight: "600",
                                },
                              ]}
                            >
                              {`Mốc kỳ BCTC: ${formatDateVi(note.period_end_date)}`}
                            </Text>
                          ) : null}
                          <Text
                            selectable
                            style={{
                              color: colors.ink.muted,
                              fontFamily: typography.fontFamily.sansPrimary,
                              fontSize: typography.scale.bodyCompact.fontSize,
                              lineHeight: typography.scale.bodyCompact.lineHeight,
                            }}
                          >
                            {sanitizeTextVi(note.content)}
                          </Text>
                          <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                            <Button
                              testID={`s16-note-edit-${note.note_id}`}
                              title="Chỉnh sửa"
                              variant="secondary"
                              size="sm"
                              onPress={() => handleStartEditNote(note)}
                            />
                            <Button
                              testID={`s16-note-delete-${note.note_id}`}
                              title="Xóa"
                              variant="destructive"
                              size="sm"
                              onPress={() => {
                                setDeleteDialogError(null);
                                setPendingDeleteNote(note);
                              }}
                            />
                          </View>
                        </>
                      )}
                    </View>
                  );
                })}
              </View>
            )}
          </>
        )}
      </View>

      <View
        testID="s16-saved-screens-section"
        style={[
          styles.card,
          {
            backgroundColor: colors.surface.surface,
            borderColor: colors.border.default,
            borderRadius: radius.lg,
            padding: spacing[4],
            gap: spacing[3],
          },
        ]}
      >
        <View style={styles.sectionHeaderRow}>
          <Text
            style={{
              color: colors.ink.primary,
              fontFamily: typography.fontFamily.sansPrimary,
              fontSize: typography.scale.sectionTitle.fontSize,
              lineHeight: typography.scale.sectionTitle.lineHeight,
              fontWeight: "700",
            }}
          >
            Bộ lọc sàng lọc đã lưu
          </Text>
          <Text
            style={[
              TABULAR_NUMS_STYLE,
              {
                color: colors.ink.muted,
                fontFamily: typography.fontFamily.monoPrimary,
                fontSize: typography.scale.label.fontSize,
                fontWeight: "600",
              },
            ]}
          >
            {String(savedScreens.length)}
          </Text>
        </View>

        {savedScreensQuery.isLoading && !savedScreensQuery.data ? (
          <SkeletonShimmer height={76} />
        ) : savedScreensQuery.error && !savedScreensQuery.data ? (
          <ErrorRetry
            message={sanitizeClientError(savedScreensQuery.error.message, 0)}
            onRetry={() => {
              void savedScreensQuery.refetch();
            }}
          />
        ) : savedScreens.length === 0 ? (
          <EmptyState
            testID="s16-saved-screens-empty"
            title="Chưa có bộ lọc đã lưu"
            description="Lưu cấu hình bộ lọc từ màn hình Sàng lọc để áp dụng lại nhanh tại đây."
            actionLabel="Mở Sàng lọc"
            onAction={() => router.push("/(tabs)/screener" as Href)}
          />
        ) : (
          <View style={{ gap: spacing[2] }}>
            {savedScreens.map((screen) => {
              const filterTags = summarizeSavedScreenFilters(screen.filters_json ?? {});
              return (
                <View
                  key={screen.screen_id}
                  testID={`s16-saved-screen-card-${screen.screen_id}`}
                  style={[
                    styles.noteCard,
                    {
                      backgroundColor: colors.surface.surfaceMuted,
                      borderColor: colors.border.default,
                      borderRadius: radius.md,
                      padding: spacing[3],
                      gap: spacing[2],
                    },
                  ]}
                >
                  <View style={styles.noteHeaderRow}>
                    <Text
                      style={{
                        color: colors.ink.primary,
                        fontFamily: typography.fontFamily.sansPrimary,
                        fontSize: typography.scale.bodyCompact.fontSize,
                        fontWeight: "700",
                        flex: 1,
                      }}
                    >
                      {sanitizeTextVi(screen.name, "Bộ lọc đã lưu")}
                    </Text>
                    <Text
                      style={[
                        TABULAR_NUMS_STYLE,
                        {
                          color: colors.ink.subtle,
                          fontFamily: typography.fontFamily.monoPrimary,
                          fontSize: typography.scale.caption.fontSize,
                        },
                      ]}
                    >
                      {formatDateVi(screen.updated_at)}
                    </Text>
                  </View>

                  {filterTags.length > 0 ? (
                    <View style={[styles.chipsRow, { gap: spacing["1_5"] }]}>
                      {filterTags.map((tag) => (
                        <View
                          key={tag}
                          style={[
                            styles.filterChip,
                            {
                              backgroundColor: colors.surface.surface,
                              borderColor: colors.border.default,
                              borderRadius: radius.sm,
                              paddingHorizontal: spacing[2],
                              paddingVertical: 3,
                            },
                          ]}
                        >
                          <Text
                            style={{
                              color: colors.ink.muted,
                              fontFamily: typography.fontFamily.monoPrimary,
                              fontSize: typography.scale.caption.fontSize,
                              fontWeight: "600",
                            }}
                          >
                            {tag}
                          </Text>
                        </View>
                      ))}
                    </View>
                  ) : null}

                  <View style={[styles.inlineActionsRow, { gap: spacing[2] }]}>
                    <Pressable
                      testID={`s16-saved-screen-apply-${screen.screen_id}`}
                      onPress={() => {
                        void triggerPrimaryActionHaptic();
                        router.push(buildScreenerHrefFromSavedScreen(screen) as Href);
                      }}
                      accessibilityRole="button"
                      accessibilityLabel={`Áp dụng bộ lọc ${screen.name}`}
                      style={({ pressed }) => [
                        styles.applyScreenBtn,
                        {
                          backgroundColor: pressed
                            ? colors.brand.primaryHover
                            : colors.brand.primary,
                          borderRadius: radius.md,
                          paddingHorizontal: spacing[3],
                          gap: spacing[1],
                        },
                      ]}
                    >
                      <Text
                        style={{
                          color: colors.brand.primaryForeground,
                          fontFamily: typography.fontFamily.sansPrimary,
                          fontSize: typography.scale.label.fontSize,
                          fontWeight: "600",
                        }}
                      >
                        Áp dụng
                      </Text>
                      <ChevronRightIcon size={14} color={colors.brand.primaryForeground} />
                    </Pressable>

                    <Button
                      testID={`s16-saved-screen-delete-${screen.screen_id}`}
                      title="Xóa"
                      variant="destructive"
                      size="sm"
                      onPress={() => {
                        setDeleteDialogError(null);
                        setPendingDeleteScreen(screen);
                      }}
                    />
                  </View>
                </View>
              );
            })}
          </View>
        )}
      </View>

      <DestructiveConfirmDialog
        testID="s16-delete-note-dialog"
        visible={Boolean(pendingDeleteNote)}
        title="Xóa ghi chú phân tích"
        description={
          pendingDeleteNote
            ? `Ghi chú "${sanitizeTextVi(pendingDeleteNote.title, pendingDeleteNote.ticker)}" sẽ bị xóa vĩnh viễn khỏi tài khoản.`
            : ""
        }
        confirmLabel="Xóa ghi chú"
        loading={deleteNoteMutation.isPending}
        errorMessage={deleteDialogError}
        onCancel={() => {
          setPendingDeleteNote(null);
          setDeleteDialogError(null);
        }}
        onConfirm={handleConfirmDeleteNote}
      />

      <DestructiveConfirmDialog
        testID="s16-delete-screen-dialog"
        visible={Boolean(pendingDeleteScreen)}
        title="Xóa bộ lọc đã lưu"
        description={
          pendingDeleteScreen
            ? `Bộ lọc "${sanitizeTextVi(pendingDeleteScreen.name)}" sẽ bị xóa khỏi không gian làm việc.`
            : ""
        }
        confirmLabel="Xóa bộ lọc"
        loading={deleteSavedScreenMutation.isPending}
        errorMessage={deleteDialogError}
        onCancel={() => {
          setPendingDeleteScreen(null);
          setDeleteDialogError(null);
        }}
        onConfirm={handleConfirmDeleteScreen}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  sectionHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  formBox: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  multilineInput: {
    minHeight: 78,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  singleLineEditInput: {
    minHeight: 44,
    borderWidth: 1,
    borderCurve: "continuous",
  },
  noteCard: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  noteHeaderRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: 8,
  },
  inlineActionsRow: {
    flexDirection: "row",
    alignItems: "center",
    flexWrap: "wrap",
  },
  chipsRow: {
    flexDirection: "row",
    flexWrap: "wrap",
  },
  filterChip: {
    borderWidth: 1,
    borderCurve: "continuous",
  },
  applyScreenBtn: {
    minHeight: 44,
    minWidth: 44,
    borderCurve: "continuous",
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "center",
  },
});
