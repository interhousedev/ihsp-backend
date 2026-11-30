"""Routes of the LMS learning side (catalog, enrollment, attempts, review)."""

from app.interfaces.http.v1.lms_learning.handlers.code_draft import (
    get_code_draft,
    put_code_draft,
)
from app.interfaces.http.v1.lms_learning.handlers.course_media import (
    get_badge_image,
    get_course_banner,
    get_course_cover,
)
from app.interfaces.http.v1.lms_learning.handlers.enroll import enroll
from app.interfaces.http.v1.lms_learning.handlers.exam import (
    get_exam_session,
    save_exam_answers,
    start_exam_module,
    submit_exam_module,
)
from app.interfaces.http.v1.lms_learning.handlers.get_attempt import get_attempt
from app.interfaces.http.v1.lms_learning.handlers.get_course import get_course
from app.interfaces.http.v1.lms_learning.handlers.get_course_landing import (
    get_course_landing,
)
from app.interfaces.http.v1.lms_learning.handlers.get_step import get_step
from app.interfaces.http.v1.lms_learning.handlers.get_video_stream import (
    get_video_captions,
    get_video_stream,
)
from app.interfaces.http.v1.lms_learning.handlers.grade_code import (
    GRADE_RESPONSES,
    grade_code,
)
from app.interfaces.http.v1.lms_learning.handlers.h5p import (
    answer_interaction,
    get_h5p_file,
    get_h5p_launch,
    record_h5p_result,
)
from app.interfaces.http.v1.lms_learning.handlers.html_widget import (
    get_html_widget_file,
    get_html_widget_launch,
)
from app.interfaces.http.v1.lms_learning.handlers.join import join
from app.interfaces.http.v1.lms_learning.handlers.list_courses import list_courses
from app.interfaces.http.v1.lms_learning.handlers.list_my_courses import (
    list_my_courses,
)
from app.interfaces.http.v1.lms_learning.handlers.list_students import list_students
from app.interfaces.http.v1.lms_learning.handlers.mark_viewed import mark_viewed
from app.interfaces.http.v1.lms_learning.handlers.media import (
    list_media_grants,
    redeem_media,
    revoke_media_grant,
)
from app.interfaces.http.v1.lms_learning.handlers.next_card import next_card
from app.interfaces.http.v1.lms_learning.handlers.override_attempt import (
    override_attempt,
)
from app.interfaces.http.v1.lms_learning.handlers.review_card import review_card
from app.interfaces.http.v1.lms_learning.handlers.save_answers import save_answers
from app.interfaces.http.v1.lms_learning.handlers.start_attempt import start_attempt
from app.interfaces.http.v1.lms_learning.handlers.submit_attempt import submit_attempt
from app.interfaces.http.v1.lms_learning.handlers.video_position import (
    get_video_position,
    save_video_position,
)
from app.interfaces.http.v1.lms_learning.handlers.widget_result import (
    get_hidden_tests,
    record_widget_result,
)

from fastapi import APIRouter
from fastapi.responses import RedirectResponse

router = APIRouter(prefix="/v1/lms", tags=["lms"])

router.add_api_route("/media/redeem", redeem_media, methods=["POST"])
router.add_api_route("/media/grants", list_media_grants, methods=["GET"])
router.add_api_route(
    "/media/grants/{grant_id}",
    revoke_media_grant,
    methods=["DELETE"],
    status_code=204,
)
router.add_api_route("/courses", list_courses, methods=["GET"])
router.add_api_route("/my-courses", list_my_courses, methods=["GET"])
router.add_api_route("/courses/{slug}", get_course, methods=["GET"])
router.add_api_route("/courses/{slug}/landing", get_course_landing, methods=["GET"])
router.add_api_route(
    "/courses/{course_id}/cover",
    get_course_cover,
    methods=["GET"],
    status_code=302,
    response_class=RedirectResponse,
)
router.add_api_route(
    "/courses/{course_id}/banner",
    get_course_banner,
    methods=["GET"],
    status_code=302,
    response_class=RedirectResponse,
)
router.add_api_route(
    "/badges/{badge_id}/image",
    get_badge_image,
    methods=["GET"],
    status_code=302,
    response_class=RedirectResponse,
)
router.add_api_route("/courses/{course_id}/enroll", enroll, methods=["POST"])
router.add_api_route("/join", join, methods=["POST"])
router.add_api_route("/courses/{course_id}/steps/{step_id}", get_step, methods=["GET"])
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/video",
    get_video_stream,
    methods=["GET"],
)
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/captions",
    get_video_captions,
    methods=["GET"],
)
router.add_api_route("/steps/{step_id}/viewed", mark_viewed, methods=["POST"])
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/attempts", start_attempt, methods=["POST"]
)
router.add_api_route("/attempts/{attempt_id}/answers", save_answers, methods=["PUT"])
router.add_api_route("/attempts/{attempt_id}/submit", submit_attempt, methods=["POST"])
router.add_api_route(
    "/steps/{step_id}/cards/{card_id}/review", review_card, methods=["POST"]
)
router.add_api_route("/steps/{step_id}/cards/next", next_card, methods=["GET"])
router.add_api_route("/courses/{course_id}/students", list_students, methods=["GET"])
router.add_api_route("/attempts/{attempt_id}", get_attempt, methods=["GET"])
router.add_api_route(
    "/attempts/{attempt_id}/override", override_attempt, methods=["POST"]
)
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/h5p",
    get_h5p_launch,
    methods=["GET"],
)
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/html-widget",
    get_html_widget_launch,
    methods=["GET"],
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/h5p-result",
    record_h5p_result,
    methods=["POST"],
)
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/result",
    record_widget_result,
    methods=["POST"],
)
router.add_api_route(
    "/courses/{course_id}/steps/{step_id}/blocks/{block_id}/hidden-tests",
    get_hidden_tests,
    methods=["POST"],
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/exam", get_exam_session, methods=["GET"]
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/exam/start",
    start_exam_module,
    methods=["POST"],
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/exam/answers",
    save_exam_answers,
    methods=["PUT"],
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/exam/submit",
    submit_exam_module,
    methods=["POST"],
)
router.add_api_route(
    "/steps/{step_id}/blocks/{block_id}/interactions/{interaction_id}/answer",
    answer_interaction,
    methods=["POST"],
)
router.add_api_route(
    "/learning/steps/{step_id}/blocks/{block_id}/position",
    get_video_position,
    methods=["GET"],
)
router.add_api_route(
    "/learning/steps/{step_id}/blocks/{block_id}/position",
    save_video_position,
    methods=["PUT"],
)
router.add_api_route(
    "/h5p/{token}/{path:path}",
    get_h5p_file,
    methods=["GET"],
    include_in_schema=False,
)
router.add_api_route(
    "/html-widgets/{token}/{path:path}",
    get_html_widget_file,
    methods=["GET"],
    include_in_schema=False,
)
router.add_api_route(
    "/learning/steps/{step_id}/blocks/{block_id}/draft",
    get_code_draft,
    methods=["GET"],
)
router.add_api_route(
    "/learning/steps/{step_id}/blocks/{block_id}/draft",
    put_code_draft,
    methods=["PUT"],
)
router.add_api_route(
    "/learning/steps/{step_id}/blocks/{block_id}/grade",
    grade_code,
    methods=["POST"],
    responses=GRADE_RESPONSES,
)
