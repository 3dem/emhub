/**
 * Created by josem on 6/3/20.
 */

/** Singleton class to manage the application URL for the data model.
 * It will automatically select 'create' or 'update' based on the provided id.
 */
class Api {
    static urls = null;

    static get(key, id) {
        const url = Api.urls[key];
        return id != null && id > 0 && !Number.isNaN(id) ? url.update : url.create;
    }
}

/**
 * Print object's attributes to the console.
 *
 * @param obj  Input object to be printed.
 * @param label Label to print before the object.
 */
function printObject(obj, label) {
    var propValue;
    console.log("object: ", label);
    for (var propName in obj) {
        propValue = obj[propName]
        console.log('   ', propName, ': ', propValue);
    }
}

/**
 * Print an Array to console.
 *
 * @param array Array to be printed.
 * @param label Label to print before the array.
 */
function printArray(array, label){
    console.log("Array: ", label);
    var i = 0;
    for (var i = 0; i < array.length; ++i) {
        console.log(i + ": " + array[i]);
    }
}

/**
 * Print a list of objects to console.
 *
 * @param objList  Input list of objects to be printed.
 * @param label Label to print before the object.
 */
function printList(objList, label) {
    console.log("List: ", label);
    var i = 0;
    for (var obj of objList) {
        i = i + 1;
        printObject(obj, "item " + i);
    }
}

/**
 * Print dictionary to the console.
 *
 * @param objDict  Input dictionary to be printed.
 * @param label Label to print before the object.
 */
function printDict(objDict, label) {
    for(var key in objDict) {
      var value = objDict[key];
      printObject(value, "key: " + key);
    }
}

/**
 * Get an attribute value from an object providing a default
 * value if the object does not have that attribute.
 *
 * @param obj  Input object.
 * @param key Attribute key name.
 * @param default_value Default value to return in case object does not
 *  contains that attribute.
 */
function getObjectValue(obj, key, default_value) {
    const objDict = nonEmpty(obj) ? obj : {};
    return key in objDict ? obj[key] : default_value;
}

const getValueByPath = (obj, path) => {
  const keys = path.split('.');
  return keys.reduce((currentValue, key) => {
    // If currentValue is null or undefined at any point,
    // it means the path is invalid, so return undefined or a default value.
    if (currentValue === null || typeof currentValue === 'undefined') {
      return null; // Or return a default value like null
    }
    return currentValue[key];
  }, obj); // Initialize the accumulator with the original object
};

/**
 * Remove an object from a list.
 *
 * @param obj Object to remove
 * @param objList List of objects
 * @returns A new list without obj.
 */
function removeObjectFromList(obj, objList) {
    var newList = [];
    for (var o of objList)
        if (o.id != obj.id)
            newList.push(o);
    return newList;
}

/**
 * Helper function to pad dates
 */
function pad(n) {
    return n < 10 ? '0' + n : n;
}

/**
 * Get date string in YYYY-MM-DD format
 */
function dateStr(date) {
    return date.getFullYear() + '/' + pad(date.getMonth() + 1) + '/' + pad(date.getDate());
}

/**
 * Get a datetime object taking date and time from two different DOM elements.
 *
 * @param dateId Id of the DOM element containing the date value
 * @param timeId Id of the DOM element containing the time value
 * @returns {Date}
 */
function dateFromValue(dateId, timeId) {
    var dateVal = $(dateId).val();

    if (timeId) {
        var timeValue = $(timeId).val();
        dateVal += ' ' + timeValue.replace('.000', ' GMT');
        timeValue = timeValue.replace(":00.000", "");
        
        if (!moment(timeValue, "HH:mm", true).isValid())
            throw "Invalid time <bold>" + timeValue + "</bold>.</br></br>" +
                  "Provide a valid time format, examples: &nbsp" +
                  "9:00, 10:15, 13:05, 23:59";
    }

    var date = new Date(dateVal);

    // If the parsing fails with date separator /, let's try with spaces
    if (isNaN(date)){
        dateVal = dateVal.replace(/\//g, ' ');
        date = new Date(dateVal);
    }
    return date;
}

/**
 * Return the same as `dataFromValue` but in ISO format.
 * @param dateId Id of the DOM element containing the date value
 * @param timeId Id of the DOM element containing the time value
 * @returns {string}
 */
function dateIsoFromValue(dateId, timeId) {
    return dateFromValue(dateId, timeId).toISOString();
}


/**
 * Get hour:minutes string HH:00 format
 */
function timeStr(date) {
    return pad(date.getHours()) + ":" + pad(date.getMinutes());
}

/** Compose `dateStr` and `timeStr`.
 * @returns {string}
 */
function datetimeStr(date) {
    return dateStr(date) + ' - ' + timeStr(date);
}

/** Return the part of the date without any time */
function dateNoTime(date) {
    var d = new Date(date.getFullYear(), date.getMonth(), date.getDate(), 0, 0, 0);
    return  d;
}

/**
 * Return true if the date is within a given range.
  * @param date Input date.
 * @param range Object containing start and end attributes.
 * @param useTime Whether to use the time or not for the comparison.
 * @returns {boolean}
 */
function dateInRange(date, range, useTime) {
    var d = date;
    var start = range.start;
    var end = range.end;

    if (!useTime) {
        d = dateNoTime(d);
        start = dateNoTime(start);
        end = dateNoTime(end);
    }

    return (d >= start && d <= end);
}

/**
 * Check if two events overlap using `dateInRange` function.
 *
 * Events should have ``start`` and ``end`` attributes.
 */
function rangesOverlap(event1, event2, useTime) {
    return (dateInRange(event1.start, event2, useTime) ||
            dateInRange(event1.end, event2, useTime));
}

/**
 * Check if one event is contained in the other using `dateInRange` function.
 *
 * Events should have ``start`` and ``end`` attributes.
 */
function rangeInside(event1, event2, useTime) {
    return (dateInRange(event1.start, event2, useTime) &&
            dateInRange(event1.end, event2, useTime));
}

/* Get all selected values from a 'select' */
function getSelectedValues(sel) {
    var opt;
    var values = new Array();

    for ( var i = 0, len = sel.options.length; i < len; i++ ) {
        opt = sel.options[i];
        if ( opt.selected === true ) {
            values.push(opt.value);
        }
    }
    return values;
}

/* Escape text to be shown as it is inside some HTML */
function dlEscape(text) {
    return String(text == null ? '' : text)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

/* Traceback block of the error and message dialogs (.dl-tb, emhub.css) */
function dlToggleTraceback(btn) {
    $(btn).closest('.dl-tb').toggleClass('dl-open');
}

function dlWrapTraceback(btn) {
    var pre = $(btn).closest('.dl-tb').find('.dl-pre');
    pre.toggleClass('dl-wrap');
    $(btn).text(pre.hasClass('dl-wrap') ? 'No wrap' : 'Wrap lines');
}

/* Copy a text to the clipboard: returns a Promise. The Clipboard API only
 * exists in secure pages (https or localhost), so over plain http the text is
 * copied from a hidden textarea instead. */
function copyTextToClipboard(text) {
    text = String(text == null ? '' : text);

    function fallback() {
        return new Promise(function (resolve, reject) {
            var area = document.createElement('textarea');
            area.value = text;
            area.setAttribute('readonly', '');
            area.style.cssText = 'position: fixed; top: 0; left: 0; opacity: 0;';
            // Inside the open modal (if any): Bootstrap keeps the focus in it
            var parent = document.querySelector('.modal.show') || document.body;
            parent.appendChild(area);
            area.select();
            area.setSelectionRange(0, text.length);
            var ok = false;
            try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
            parent.removeChild(area);
            ok ? resolve() : reject(new Error('Could not copy to the clipboard'));
        });
    }

    if (navigator.clipboard && window.isSecureContext)
        return navigator.clipboard.writeText(text).catch(fallback);
    return fallback();
}

function dlCopyTraceback(btn) {
    var content = $(btn).closest('.modal-content');
    var note = content.find('.dl-tb-note');
    var pre = content.find('.dl-pre');
    var msg = content.find('.dl-errbox, .dl-msg').first().text().trim();
    var text = (msg ? msg + '\n\n' : '') + pre.text();

    function selectPre() {
        var range = document.createRange();
        range.selectNodeContents(pre[0]);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        note.text('Traceback selected: press Ctrl+C (Cmd+C) to copy it');
    }

    if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(text).then(function () {
            note.text('Copied the message and the traceback');
        }, selectPre);
    }
    else
        selectPre();
}

/* Title of the message dialogs: 'ERROR' -> 'Error', 'NOT IMPLEMENTED' -> 'Not implemented' */
function dlTitle(title) {
    title = String(title || '').trim().replace(/:$/, '');
    if (title.length > 1 && title === title.toUpperCase() && /[A-Z]/.test(title))
        title = title.charAt(0) + title.slice(1).toLowerCase();
    return title;
}

/* Kind of message from its title, to pick the icon */
function dlKind(title) {
    if (/^(error|failed|failure|invalid|not implemented)/i.test(title))
        return 'danger';
    if (/^(success|done|saved|created|updated|deleted|operation completed)/i.test(title))
        return 'success';
    return 'info';
}

var DL_ICONS = {
    info: 'fa-info-circle dl-icon-info',
    success: 'fa-check-circle dl-icon-success',
    question: 'fa-question-circle dl-icon-question',
    danger: 'fa-exclamation-triangle dl-icon-danger'
};

/* Modal of the message dialogs, removed from the page when closed */
function dlModal(id, kind, title, bodyHtml, footerHtml) {
    $('#' + id).remove();
    var modal = $(
        '<div class="modal" id="' + id + '" tabindex="-1" role="dialog" aria-labelledby="' + id + '-title" aria-hidden="true">' +
        '  <div class="modal-dialog modal-dialog-centered dl-form" role="document" style="max-width: 560px">' +
        '    <div class="modal-content">' +
        '      <div class="modal-header">' +
        '        <h4 class="modal-title" id="' + id + '-title"><i class="fas ' + DL_ICONS[kind] + ' dl-icon"></i><span>' + title + '</span></h4>' +
        '        <button type="button" class="close" data-dismiss="modal" aria-label="Close"><span aria-hidden="true">&times;</span></button>' +
        '      </div>' +
        '      <div class="modal-body">' + bodyHtml + '</div>' +
        '      <div class="modal-footer"><span class="dl-note dl-tb-note"></span>' + footerHtml + '</div>' +
        '    </div>' +
        '  </div>' +
        '</div>');
    modal.on('hidden.bs.modal', function () { modal.remove(); });
    return modal;
}

/**
 * Show a dialog with a message.
 *
 * @param title Title of the dialog ('ERROR' shows an error dialog).
 * @param msg Message to display (HTML).
 * @param extra Optional error details (e.g. a traceback), shown folded.
 */
function showMessage(title, msg, extra) {
    var kind = dlKind(dlTitle(title));
    var body = '';

    if (nonEmpty(msg))
        body += '<div class="' + (kind === 'danger' ? 'dl-errbox' : 'dl-msg') + '">' + msg + '</div>';

    if (nonEmpty(extra)) {
        var nlines = String(extra).trim().split('\n').length;
        body +=
            '<div class="dl-tb">' +
            '  <div class="dl-tb-bar"' + (nonEmpty(msg) ? '' : ' style="margin-top: 0"') + '>' +
            '    <button type="button" class="dl-link" onclick="dlToggleTraceback(this)">' +
            '      <span class="dl-tb-caret"><i class="fas fa-angle-right"></i></span> Error details (' + nlines + ' lines)</button>' +
            '    <span class="dl-tb-tools">' +
            '      <button type="button" class="dl-link" onclick="dlWrapTraceback(this)">Wrap lines</button>' +
            '      <button type="button" class="dl-link" onclick="dlCopyTraceback(this)"><i class="far fa-copy mr-1"></i>Copy</button>' +
            '    </span>' +
            '  </div>' +
            '  <pre class="dl-pre">' + dlEscape(extra) + '</pre>' +
            '</div>';
    }

    var modal = dlModal('msg-modal', kind, dlTitle(title) || 'Message', body,
        '<button type="button" class="btn btn-primary" id="okButton" data-dismiss="modal">OK</button>');
    modal.modal('show');
}

/**
 * Show a dialog with an ERROR message.
 *
 * @param msg Message to display. An 'ERROR...' message with a Python
 *    traceback is split in the message and the folded traceback.
 */
function showError(msg) {
    msg = String(msg == null ? '' : msg);
    var title = 'Error';
    var body = msg;
    var extra = null;

    if (msg.startsWith('ERROR')) {
        var index = msg.indexOf('Traceback');
        if (index >= 0) {
            body = msg.substring(0, index);
            extra = msg.substring(index);
        }
        body = body.replace(/^ERROR\s*:?\s*/, '').trim();
        // Errors with only the traceback: use its last line as the message
        if (!body && extra) {
            var lines = extra.trim().split('\n');
            body = dlEscape(lines[lines.length - 1]);
        }
    }
    showMessage(title, body, extra);
}

/* Generic Confirm func */
/**
 * Display a confirmation dialog that could trigger a callback function.
 * @param heading Title to be display for the confirmation.
 * @param question Question asked for confirmation. (e.g. Do want to delete this entry?)
 * @param cancelButtonTxt Label for the Cancel-Button (e.g. Cancel)
 * @param okButtonTxt Label for the OK-Button (e.g. OK, Update, Delete).
 *    Delete, Remove or Discard actions get a red button.
 * @param callback Callback function to be called if the OK-Button is called
 */
function confirm(heading, question, cancelButtonTxt, okButtonTxt, callback) {
    var danger = /^(delete|remove|discard)/i.test(String(okButtonTxt || '').trim());
    var confirmModal = dlModal('yesno-modal', 'question', dlTitle(heading),
        '<div class="dl-msg" id="yesno-body">' + question + '</div>',
        '<button type="button" class="btn btn-light border" data-dismiss="modal">' + cancelButtonTxt + '</button>' +
        '<button type="button" class="btn ' + (danger ? 'btn-danger' : 'btn-primary') + '" id="okButton">' + okButtonTxt + '</button>');

    confirmModal.find('#okButton').click(function(event) {
      callback();
      confirmModal.modal('hide');
    });

    confirmModal.modal('show');
};
/* END Generic Confirm func */

/**
 * Show a 'NOT IMPLEMENTED' message dialog.
 */
function notImplemented(msg) {
    showMessage("NOT IMPLEMENTED", msg);
}


function getInputValue(element) {
    var type = $(element).prop('type');
    var value = null;

    if (type == 'checkbox')
        value = $(element).prop('checked');
    else if (type == 'radio')
        value = $('input[name="' + element.name + '"]:checked').val();
    else
        value = $(element).val();

    return value;
}


function setInputValue(element, value) {
    var type = $(element).prop('type');

    if (type == 'checkbox')
        value = $(element).prop('checked', Boolean(value));
    else if (type == 'radio')
        value = $('input[name="' + element.name + '"]:checked').val();
    else if ($(element).hasClass('selectpicker'))
        $(element).selectpicker('val', value);
    else
        value = $(element).val(value);

    return value;
}


function nonEmpty(value) {
    var type = typeof value;

    if (value === null || type === 'undefined')
        return false;

    if (type === 'string')
        return value.trim().length > 0;

    if (type === 'number')
        return true;

    if (Array.isArray(value))
        return value.length > 0;

    if (type === 'object')
        return Object.keys(value).length > 0;

    return Boolean(value);
}


function row_setValues(row, values){
    $(row).find(':input').each(function () {
        var col = $(this).data('key');
        if (col in values) {
            var value = values[col];

            if (nonEmpty(value))
                setInputValue(this, value);
        }
    });
}


function row_getValues(row, includeEmpty){
    var values = {};
    $(row).find(':input').each(function () {
        var value = getInputValue(this);
        if (includeEmpty || nonEmpty(value)) {
            var col = $(this).data('key');
            if (col)
                values[col] = value;
        }
    });
    return values;
}


function getFormAsJson(formId, includeEmpty){
    var json = {};

    $('#' + formId + ' *').filter(':input').each(function(){
        var key = $(this).data('key');
        if (key)
            json[key] = getInputValue(this);
    });

    $('#' + formId + " table").each(function () {
        var row_list = [];

        $(this).find('.data-row').each(function () {
            var values = row_getValues(this, includeEmpty);
            if (nonEmpty(values))
                row_list.push(values);
        });
        json[this.id] = row_list;
    });

    if (includeEmpty)
        return json;

    var newJson = {};
    for (var propName in json) {
        propValue = json[propName]
        if (propValue)
            newJson[propName] = propValue;
    }
    return newJson;
} // function getFormAsJson


/**
 * Show the params of a form that have 'show_if' (data-show-if) only when
 * the field they name is set, and update them when a value changes.
 *
 * @param formId Id of the form.
 */
function formShowIf(formId) {
    var form = $('#' + formId);

    function update() {
        var values = getFormAsJson(formId, true);
        form.find('[data-show-if]').each(function () {
            var value = values[$(this).data('show-if')];
            if (typeof value === 'string')
                value = value.trim();
            $(this).toggle(Array.isArray(value) ? value.length > 0 : Boolean(value));
        });
    }
    form.on('change', ':input', update);
    update();
}


function getFilesFromForm(formId) {
    var json = {};

    $('#' + formId + ' *').filter(':input').each(function(){
        var key = this.id.replace('--file', '');
        if (key && $(this).prop('type') === 'file')
           if (this.files && this.files[0])
                json[key] = this.files[0];
    });

    return json;
}


function create_sparkline(id, values, args) {
    const new_args = Object.assign({
        type: 'line',
        width: '99.5%',
        height: '50',
        lineColor: '#5969ff',
        fillColor: '#dbdeff',
        lineWidth: 2,
        spotColor: undefined,
        minSpotColor: undefined,
        maxSpotColor: undefined,
        highlightSpotColor: undefined,
        highlightLineColor: undefined,
        resize: true
    }, args);

    $(id).sparkline(values, new_args);
}

/**
 * Make an AJAX request to the server expecting html result.
 * @param url URL to make the AJAX request
 * @param params dictionary with parameters to retrieve the content.
 */
function get_ajax_html(url, params) {
    return $.ajax({
        url: url,
        type: "POST",
        data: params,
        dataType: "html"
    });
}

/**
 * Make an AJAX request to the server, getting the URL for a specific content page
 * @param content_id content id that will be requested from the server
 * @param params dictionary with extra parameters to retrieve the content.
 */
function get_ajax_content(content_id, params) {

    if (params == null)
        params = {content_id: content_id};
    else
        params.content_id = content_id;

    return get_ajax_html(content_url, params);
}

/**
 * Make an AJAX request to retrieve some content and set it as the HTML
 * of the container.
 *
 * @param container_id: Container that will receive the HTML content
 * @param ajaxContent: already created AJAX content
 */
function load_html_from_ajax(container_id, ajaxContent, afterLoad) {
    ajaxContent.done(function(html) {
        $('#' + container_id).html(html);
        if (nonEmpty(afterLoad))
            setTimeout(afterLoad, 500);  // after half second
    });

    ajaxContent.fail(ajax_request_failed);
}

/**
 * Make an AJAX request to retrieve some content and set it as the
 * HTML of a modal dialog.
 *
 * @param container_id: ID of the element used as modal
 * @param ajaxContent: already created AJAX content
 */
function show_modal_from_ajax(container_id, ajaxContent) {
    ajaxContent.done(function(html) {
        $('#' + container_id).html(html);
        $('#' + container_id).modal('show');
    });

    ajaxContent.fail(function(jqXHR, textStatus) {
        showError( "Request failed: " + textStatus );
    });
}

/**
 * Make an AJAX request sending json data to some url in the server
 * @param url: URL to send the ajax request
 * @param attrs: json data to send
 * @param done: callback when the request is done
 * @param fail: callback when the request failed
 */
function send_ajax_json(url, attrs, done, fail){
    var ajaxContent = $.ajax({
        url: url,
        type: "POST",
        data: JSON.stringify({attrs: attrs}),
        contentType: 'application/json; charset=utf-8',
        dataType: "json"
    });

    ajaxContent.done(done);
    if (!fail)
        fail = ajax_request_failed;
    ajaxContent.fail(fail);
}

/**
 * Make an AJAX request sending data from a web Form as json to some url in the server
 * @param url: URL to send the ajax request
 * @param formData: Form data to be sent as JSON
 * @param done: callback when the request is done
 * @param fail: callback when the request failed
 */
function send_ajax_form(url, formData, done, fail){
    var ajaxContent = $.ajax({
        url: url,
        type: "POST",
        data: formData,
        processData: false,
        contentType: false,
        dataType: "json"
    });

    ajaxContent.done(done);
    if (!fail)
        fail = ajax_request_failed;
    ajaxContent.fail(fail);
}

/**
 * Generic handler for when an AJAX request is done.
 *
 * @param jsonResponse response from the request.
 * @param expectedKey expected key in the response if it succeeded
 */
function ajax_request_done(jsonResponse, expectedKey){
    var error = null;

    if (expectedKey in jsonResponse) {
    }
    else if ('error' in jsonResponse) {
        error = jsonResponse.error;
    }
    else {
        error = 'Unexpected response from server.'
    }

    if (error)
        showError(error);
    else {
        location.reload();
    }
}

/**
 * Generic handler for when an AJAX request failed.
 */
function ajax_request_failed(jqXHR, textStatus) {
    showError("Ajax Request FAILED: " + textStatus );
}

function savePdf(contentId) {

    var elementHTML = $('#' + contentId).html();

    var opt = {
        margin:       10,
        filename:     'myfile.pdf',
        //pagebreak:  { mode: '', before: '.before', after: '.after', avoid: '.avoid' },
        pagebreak: {mode: 'legacy'},
        image:        { type: 'jpeg', quality: 0.98 },
        html2canvas: {
            dpi: 192,
            scale:4,
            letterRendering: true,
            useCORS: true
        },
    };

    html2pdf(elementHTML, opt);
}


function setLoading(containerId) {
    var loadingHtml = '<div class="row align-items-start ml-3 mt-3"><div class="row"><h3 class="mt-2 mr-3 text-black-50">Loading...</h3><div class="spinner-border ml-auto" role="status" aria-hidden="true"></div></div></div>';
      // Set loading message and load summary page
      $('#' + containerId).html(loadingHtml);
}

function load_overview(title, ajax_content, afterLoad){

    $('#overview-modal-title').text(title);
    setLoading('overview-content');
    $('#overview-modal').modal('show');
     load_html_from_ajax('overview-content', ajax_content, afterLoad);
}

/**
 * Show a markdown page (templates/pages/<page_id>.md) in a wide modal dialog.
 * @param page_id: id of the page to show
 * @param title: modal title, if empty the first heading of the page is used
 */
function showPageModal(page_id, title) {
    var modal = $('#page-modal');
    modal.html(
        '<div class="modal-dialog modal-dialog-centered modal-dialog-scrollable modal-xl" role="document" style="max-width: 80%">' +
        '  <div class="modal-content">' +
        '    <div class="modal-header">' +
        '      <h3 class="modal-title mb-0" id="page-modal-title"></h3>' +
        '      <button type="button" class="close" data-dismiss="modal" aria-label="Close">' +
        '        <span aria-hidden="true">&times;</span>' +
        '      </button>' +
        '    </div>' +
        '    <div class="modal-body" id="page-modal-content"></div>' +
        '  </div>' +
        '</div>');
    $('#page-modal-title').text(title || '');
    setLoading('page-modal-content');
    modal.modal('show');

    var ajaxContent = get_ajax_content('page_body', {page_id: page_id});
    ajaxContent.done(function(html) {
        // Errors come as a full modal dialog, replace ours with it
        if (html.indexOf('error-modal-title') >= 0) {
            modal.html(html);
            return;
        }
        var content = $('#page-modal-content');
        content.html(html);
        // Use the first heading as title, if not provided
        if (!title) {
            var h1 = content.find('h1').first();
            $('#page-modal-title').text(h1.text() || page_id);
            h1.remove();
        }
    });
    ajaxContent.fail(ajax_request_failed);
}

/**
 * Open links with a data-page-modal attribute in the page modal, e.g:
 *   <a href="..." data-page-modal="booking_rules">Booking Rules</a>
 * An optional data-page-title attribute sets the modal title.
 */
$(document).on('click', '[data-page-modal]', function(e) {
    if (e.ctrlKey || e.metaKey || e.shiftKey)
        return;  // let the browser open the href (e.g. in a new tab)
    e.preventDefault();
    var page_id = this.dataset.pageModal;
    var title = this.dataset.pageTitle;
    // If the link is inside another modal (e.g. a News dialog), close it first
    var parent = $(this).closest('.modal');
    if (parent.length && parent.attr('id') !== 'page-modal') {
        parent.one('hidden.bs.modal', function() { showPageModal(page_id, title); });
        parent.modal('hide');
    }
    else
        showPageModal(page_id, title);
});

function loadTextFileOverview(args){
    var title = getObjectValue(args, "title", args.file_path)
    load_overview(title, get_ajax_content('processing_textfile_overview', args));
}

function loadStarOverview(path, tableName, afterLoad) {
    var args = {
        file_path: path
    };
    if (nonEmpty(tableName))
        args.default_table = tableName;
    load_overview(path, get_ajax_content('processing_star_overview', args), afterLoad);
}

function loadStarRows(path, tableName) {
     load_html_from_ajax('star_card_content',
              get_ajax_content('processing_run_overview',
                  getArgs({file_path: path, table_name: tableName})));
}


//----------------------------- Table related functions --------------------------
function table_getTemplateRow(table_id){
    return document.getElementById(table_id + '-ROW-TEMPLATE');
}

function table_createNewRow(table_id){
    var rowElement = table_getTemplateRow(table_id);

    var newRow = rowElement.cloneNode(true);
    var nextid = rowElement.parentNode.dataset.nextid;
    newRow.id = table_id + "-row-" + nextid;
    newRow.className = "data-row";
    newRow.style.display = "table-row";
    $(newRow).find('*').each(function () {
        if (this.id) {
            this.id = this.id.replace(table_id + '-ROW-TEMPLATE', newRow.id);
        }
    });
    rowElement.parentNode.dataset.nextid = parseInt(nextid) + 1;
    return newRow;
}

function table_addRow(table_id){
    var rowTemplate = table_getTemplateRow(table_id);
    var newRow = table_createNewRow(table_id);
    rowTemplate.parentNode.appendChild(newRow);
    //$('.data-row select').selectpicker('refresh');
    $(newRow).find(' select').each(function () {
         $(this).addClass('selectpicker');
            $(this).selectpicker('refresh');
     });

    return newRow;
}

function table_getSelectedRows(table_id){
    var rows = []
    $('#' + table_id).find('.row-checkbox').each(function () {
        if ($(this).prop('checked'))  // get row id
            rows.push(this.parentElement.parentElement.parentElement);
    });
    return rows;
}

function table_getEmptyRows(table_id){
    var rows = []
    $('#' + table_id).find('.data-row').each(function () {
        var values = row_getValues(this, false);

        if (jQuery.isEmptyObject(values))
            rows.push(this);
    });
    return rows;
}

function table_deleteRows(table_id){
    var rows = table_getSelectedRows(table_id);
    if (rows.length > 0) {
        for (var row of rows)
            row.remove();
    }
    else
        showError("Select rows to Remove");
}

function table_copyRows(table_id){
    var rows = table_getSelectedRows(table_id);

    if (rows.length > 0) {
        var rowValues = []
        for (var row of rows) {
            var values = row_getValues(row);
            if (!jQuery.isEmptyObject(values))
                rowValues.push(values);
        }
        table_setRowValues(table_id, rowValues);
    }
    else
        showError("Select rows to Clone");
}

function table_rowsToClipboard(table_id) {
    var rows = table_getSelectedRows(table_id);
    if (rows.length > 0) {
        var data = [];
        for (var row of rows)
            data.push(row_getValues(row));
        copyTextToClipboard(JSON.stringify(data)).catch(function () {
            showError("Could not copy the row values to the clipboard.");
        });
    }
    else
        showError("Select rows to Copy values");
}

/* Set row values, filling empty rows or adding new ones
* Used from clipboard or duplicating rows.
*/
function table_setRowValues(table_id, rowValues) {
    var emptyRows = table_getEmptyRows(table_id);
    for (var i = 0; i < rowValues.length; ++i){
        var values = rowValues[i];

        var row = i < emptyRows.length ? emptyRows[i] : table_addRow(table_id);
        row_setValues(row, values);
    }
    $('.selectpicker').selectpicker('render');
}

/* Paste the rows copied with table_rowsToClipboard. Reading the clipboard has
 * no fallback: the browser only allows it in secure pages (https or localhost)
 * and with the permission of the user, so each failure tells its cause. */
function table_clipboardToRows(table_id) {
    if (!navigator.clipboard || !navigator.clipboard.readText || !window.isSecureContext) {
        showError("Rows can not be pasted here: the browser only lets a page read " +
                  "the clipboard over a secure connection (https) and this page is open over " +
                  location.protocol.replace(':', '') + ". Open EMhub with https to paste rows, " +
                  "or add the rows by hand.");
        return;
    }

    navigator.clipboard.readText().then(function (clipText) {
        var rows = null;
        try { rows = JSON.parse(clipText); } catch (e) { rows = null; }
        if (!Array.isArray(rows) || !rows.length) {
            showError("The clipboard does not have rows copied from a table. " +
                      "Select rows and use Copy first, then Paste.");
            return;
        }
        table_setRowValues(table_id, rows);
    }, function (err) {
        if (err && err.name === 'NotAllowedError')
            showError("The browser did not allow this page to read the clipboard. " +
                      "Allow clipboard access for this site (the icon in the address bar, " +
                      "or the site settings of the browser) and paste again.");
        else
            showError("The clipboard could not be read: " + (err && err.message ? err.message : err));
    });
}

//----------------------------- FileBrowser related functions --------------------------

function filebrowser_onBrowse(element){
    var fileId = element.id.replace('--browse', '--file');
    $('#' + fileId).change(function(){
    filebrowser_updateFilePath( this );
});
    $('#' + fileId).click();
}

function filebrowser_onClear(element){
    var textId = element.id.replace('--clear', '--text');
    $('#' + textId).val('');
}

function filebrowser_updateFilePath(fileUpload) {
    if ( fileUpload.files && fileUpload.files[0] ){
        var textId = fileUpload.id.replace("--file", "--text");
        $('#' + textId).val(fileUpload.files[0].name);
    }
}

function filebrowser_onView(fileUpload, entry_id){
    var textId = fileUpload.id.replace("--view", "--text");
    let fileName = $('#' + textId).val();
    // alert("Viewing file: " + fileName + " from input: " + textId);
    showEntryImage(entry_id, fileName)
}


function filebrowser_onDownload(fileUpload, entry_id){
    var textId = fileUpload.id.replace("--download", "--text");
    let fileName = $('#' + textId).val();
    // // alert("Viewing file: " + fileName + " from input: " + $('#' + textId).attr('name'));
    // let params = {
    //
    // }
    // var ajaxContent = $.ajax({
    //     url: endpoint,
    //     type: "POST",
    //     contentType: 'application/json; charset=utf-8',
    //     data: JSON.stringify({attrs: attrs}),
    //     dataType: "json"
    // });
    //
    // ajaxContent.done(handleAjaxDone);
    // ajaxContent.fail(handleAjaxFail);

    //send_ajax_json(Api.urls.entry.image, {entry_id: entry_id, file: fileName})
    var ajaxContent = $.ajax({
        url: Api.urls.entry.image,
        type: "POST",
        data: {entry: entry_id, file: fileName},
        //contentType: 'application/json; charset=utf-8',
        dataType: "json"
    });

    //ajaxContent.done(done);
    ajaxContent.fail(ajax_request_failed);
}

//------------------------- Modal dialogs with tabs -------------------------

/**
 * Keep a modal dialog with tabs at the same height whatever tab is selected,
 * and always inside the browser window (with its buttons visible).
 *
 * Each tab content takes the height of its tallest pane.  If the dialog
 * would then be taller than the window, the outermost tab content gets
 * shorter by that much and scrolls inside instead.
 * Done when a dialog is shown, when one of its tabs is shown (content
 * may have been loaded since) and when the window is resized.
 * A dialog that sizes itself opts out with data-tab-fit="off".
 */
function fitModalTabs(modal) {
    var $modal = $(modal);
    if (!$modal.hasClass('show') ||
        $modal.find('[data-tab-fit="off"]').addBack('[data-tab-fit="off"]').length)
        return;

    var tabContents = $modal.find('.tab-content').get();
    if (!tabContents.length)
        return;

    var content = $modal.find('.modal-content')[0];
    var dialog = $modal.find('.modal-dialog')[0];
    if (!content || !dialog)
        return;

    var depth = function (el) { return $(el).parentsUntil($modal, '.tab-content').length; };
    var extra = function (el) {  // padding and borders (box-sizing: border-box)
        var cs = getComputedStyle(el);
        return ['paddingTop', 'paddingBottom', 'borderTopWidth', 'borderBottomWidth']
            .reduce(function (sum, k) { return sum + (parseFloat(cs[k]) || 0); }, 0);
    };

    // Back to the natural layout, with every pane shown to measure them
    tabContents.forEach(function (tc) {
        tc.style.height = tc.style.minHeight = tc.style.overflowY = '';
    });
    var $panes = $(tabContents).children('.tab-pane');
    var displays = $panes.map(function () { return this.style.display; }).get();
    $panes.each(function () { this.style.display = 'block'; });

    // Innermost first: an outer pane is then measured with its inner
    // tab contents already at the height of their tallest pane
    tabContents.sort(function (a, b) { return depth(b) - depth(a); });
    var heights = tabContents.map(function (tc) {
        var h = 0;
        $(tc).children('.tab-pane').each(function () {
            h = Math.max(h, $(this).outerHeight(true));
        });
        h = Math.ceil(h + extra(tc));
        tc.style.height = h + 'px';
        return h;
    });

    $panes.each(function (i) { this.style.display = displays[i]; });

    // How much taller than the window is the dialog (its margins included)
    var cs = getComputedStyle(dialog);
    var over = content.getBoundingClientRect().height + parseFloat(cs.marginTop) +
        parseFloat(cs.marginBottom) - window.innerHeight;

    tabContents.forEach(function (tc, i) {
        var h = heights[i];
        tc.style.height = '';
        if (over > 0 && depth(tc) === 0) {
            var fit = Math.max(150, h - over);
            over -= h - fit;
            tc.style.height = fit + 'px';
            tc.style.overflowY = 'auto';
        } else {
            tc.style.minHeight = h + 'px';
        }
    });
}

$(document).on('shown.bs.modal', '.modal', function () {
    fitModalTabs(this);
});

$(document).on('shown.bs.tab', '.modal', function (e) {
    // Keep where the other tab contents are scrolled, start the new tab at the top
    var pane = $($(e.target).attr('href'))[0];
    var $tcs = $(this).find('.tab-content');
    var scrolls = $tcs.map(function () { return this.scrollTop; }).get();
    fitModalTabs(this);
    $tcs.each(function (i) {
        this.scrollTop = (pane && pane.parentElement === this) ? 0 : scrolls[i];
    });
});

$(window).on('resize', function () {
    window.clearTimeout(window.fitModalTabsTimer);
    window.fitModalTabsTimer = window.setTimeout(function () {
        $('.modal.show').each(function () { fitModalTabs(this); });
    }, 150);
});


//----------------------------- Utils functions --------------------------

/** Make all elements of the same height. Input can be a list of id's or a pattern. */
function makeSameHeight(className){
    var maxHeight = 0;
    var selector = '.' + className;

    $(selector).each(function (){
        maxHeight = Math.max(maxHeight, $(this).height());
    });

    $(selector).each(function (){
        $(this).css('height', maxHeight + "px");
    });
}

/**
 * Like makeSameHeight, but only matches elements on the same horizontal row.
 * Elements with the same class whose top offset differs by at most tolerancePx
 * are treated as one row; height is equalized within each row only.
 *
 * @param {string} className - CSS class (without dot), same as makeSameHeight.
 * @param {number} [tolerancePx=8] - Max vertical distance (px) between tops to count as the same row.
 */
function makeSameHeightPerRow(className, tolerancePx) {
    var tol = tolerancePx != null ? tolerancePx : 8;
    var selector = '.' + className;
    var $els = $(selector);
    if ($els.length === 0) {
        return;
    }

    var items = [];
    $els.each(function () {
        var $el = $(this);
        items.push({ $el: $el, top: $el.offset().top, left: $el.offset().left });
    });

    items.sort(function (a, b) {
        if (Math.abs(a.top - b.top) > tol) {
            return a.top - b.top;
        }
        return a.left - b.left;
    });

    var rowTop = items[0].top;
    var row = [items[0]];
    var rows = [];

    for (var i = 1; i < items.length; i++) {
        if (Math.abs(items[i].top - rowTop) <= tol) {
            row.push(items[i]);
        } else {
            rows.push(row);
            row = [items[i]];
            rowTop = items[i].top;
        }
    }
    rows.push(row);

    for (var r = 0; r < rows.length; r++) {
        var maxHeight = 0;
        var cells = rows[r];
        for (var j = 0; j < cells.length; j++) {
            maxHeight = Math.max(maxHeight, cells[j].$el.height());
        }
        for (var k = 0; k < cells.length; k++) {
            cells[k].$el.css('height', maxHeight + 'px');
        }
    }
}


class Timer {
    constructor() {
        this.startTime = new Date();
    }

    tic() {
      this.startTime = new Date();
    };

    toc(msg) {
        var timeDiff = new Date() - this.startTime; //in ms
        // strip the ms
        timeDiff /= 1000;
        // get seconds
        return timeDiff.toFixed(2);
    }

}  // class Timer

//Taken from https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide/Regular_Expressions
function escapeRegExp(string) {
  return string.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'); // $& means the whole matched string
}

function replaceAll(str, match, replacement){
   return str.replace(new RegExp(escapeRegExp(match), 'g'), ()=>replacement);
}

function sanitizeAndStripAccents(str) {
  // 1) Replace any sequence of non-letter/non-number with a single underscore
  let out = str.replace(/[^\p{L}\p{N}]+/gu, '_');
  // 2) Collapse multiple underscores
  out = out.replace(/_+/g, '_');
  // 3) Trim leading/trailing underscores
  out = out.replace(/^_+|_+$/g, '');
  // 4) Remove accents/diacritics by decomposing + stripping combining marks
  // NFD decomposes letters like "é" -> "e" + "́" (combining mark)
  // \p{M} matches all combining marks
  out = out.normalize('NFD').replace(/\p{M}+/gu, '');
  return out;
}

function getBasename(pathStr) {
    // Find the last occurrence of '/' or '\'
    const lastSeparatorIndex = Math.max(pathStr.lastIndexOf('/'), pathStr.lastIndexOf('\\'));
    // Extract the part after the last separator
    const filename = pathStr.substring(lastSeparatorIndex + 1);
  
    return filename;
  }

  function randomUUID() {    
    return ([1e7]+-1e3+-4e3+-8e3+-1e11).replace(/[018]/g, c =>
      (c ^ (crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> c / 4)).toString(16)
    );
  }
/* DataTable for the manager and admin pages (mp-*): the rows scroll inside an
 * mp-scroll panel, with an outside search box and a count label.
 * options: search (selector of the search input), count (selector of the
 * count label), noun ('entries'), scrollClass ('rw-scroll'), dt (DataTables
 * options, e.g. data, columns, order, deferRender). */
function mpDataTable(selector, options) {
    options = options || {};
    var noun = options.noun || 'rows';
    var fmt = function (n) { return n.toLocaleString('en-US'); };
    var dt = $(selector).DataTable($.extend({
        dom: '<"mp-scroll ' + (options.scrollClass || 'rw-scroll') + '"rt>ip',
        pageLength: 100,
        lengthChange: false,
        autoWidth: false,
        language: {
            info: '_START_–_END_ of _TOTAL_', infoEmpty: '', infoFiltered: '',
            emptyTable: 'Nothing here yet.', zeroRecords: 'Nothing matches the filters.',
            paginate: {previous: '‹', next: '›'}
        }
    }, options.dt || {}));

    if (options.search)
        $(options.search).on('input', function () { dt.search(this.value).draw(); });

    if (options.count) {
        var updateCount = function () {
            var info = dt.page.info();
            $(options.count).text(info.recordsDisplay === info.recordsTotal
                ? fmt(info.recordsTotal) + ' ' + noun
                : fmt(info.recordsDisplay) + ' of ' + fmt(info.recordsTotal) + ' ' + noun);
        };
        dt.on('draw', updateCount);
        updateCount();
    }
    return dt;
}

/* One-line preview of a JSON value (for the rw-json cells) */
function jsonPreview(value, maxLength) {
    var text = (value === null || value === undefined) ? '' :
        (typeof value === 'string' ? value : JSON.stringify(value));
    maxLength = maxLength || 200;
    return text.length > maxLength ? text.slice(0, maxLength) + '…' : text;
}

/* Escape a value to put it in HTML */
function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&#34;').replace(/'/g, '&#39;');
}

/* ---------------- Page theme (light / dark content) ------------------
 * The switch of the top bar (#emh-theme-switch) toggles the class
 * .emh-theme-dark on <html>: emhub-dark.css darkens the content area with it
 * (the top bar and the sidebar stay light). main_stylesheet.html sets that
 * class from the stored choice before the first paint. Pages with their own dark styles
 * mark their root with .emh-theme-page and get .emh-dark too (Tomography
 * pages). The choice is shared with the emflow widgets through their
 * localStorage key: they tell their changes with the 'emflow:themechange'
 * window event and follow ours with 'emflow:settheme'. Pages that redraw
 * something on a change listen to the jQuery window event 'emh:themechange'.
 */
var EMH_THEME_KEY = 'emflow:theme';

/** The stored theme: 'dark' or 'light' (default). */
function emhStoredTheme() {
    try {
        return localStorage.getItem(EMH_THEME_KEY) === 'dark' ? 'dark' : 'light';
    } catch (e) {
        return 'light';
    }
}

/** Apply a theme to the content (and remember it if store). */
function emhSetPageTheme(theme, store) {
    var dark = theme === 'dark';
    theme = dark ? 'dark' : 'light';
    document.documentElement.classList.toggle('emh-theme-dark', dark);
    $('.emh-theme-page').toggleClass('emh-dark', dark);
    $('#emh-theme-switch').attr({'aria-checked': dark,
                                 title: dark ? 'Light theme' : 'Dark theme'});
    if (store) {
        try { localStorage.setItem(EMH_THEME_KEY, theme); } catch (e) {}
    }
    $(window).trigger('emh:themechange', [theme]);
    return theme;
}

/** Switch the theme, remembered for the next visits; the emflow widgets of
 * the page follow it. */
function emhToggleTheme() {
    var theme = emhSetPageTheme(emhStoredTheme() === 'dark' ? 'light' : 'dark', true);
    window.dispatchEvent(new CustomEvent('emflow:settheme', {detail: {theme: theme}}));
    return theme;
}

// The emflow widgets change the theme with their own buttons
window.addEventListener('emflow:themechange', function (e) {
    emhSetPageTheme(e.detail && e.detail.theme, false);
});

// The state of the top bar switch
$(function () { emhSetPageTheme(emhStoredTheme(), false); });

/* ---------- Collapsible left sidebar ----------
 * The button at the right of the first section label (main_sidebar_toggle.html)
 * toggles the class .emh-sidebar-collapsed on <html>: the sidebar only shows
 * the icons (emhub.css, from 992px wide). The choice is remembered in
 * localStorage and set before the first paint by main_stylesheet.html.
 */
var EMH_SIDEBAR_KEY = 'emhub:sidebar';

function emhSidebarCollapsed() {
    return document.documentElement.classList.contains('emh-sidebar-collapsed');
}

/** Collapse or expand the sidebar (and remember it if store). */
function emhSetSidebar(collapsed, store) {
    var changed = collapsed !== emhSidebarCollapsed();
    document.documentElement.classList.toggle('emh-sidebar-collapsed', collapsed);
    var label = collapsed ? 'Expand sidebar' : 'Collapse sidebar';
    $('#emh-sb-toggle').attr({'aria-expanded': !collapsed, 'aria-label': label, title: label});
    // Names of the links as tooltips, only when collapsed
    $('#sidebar-sections .nav-link[data-emh-label]').each(function () {
        if (collapsed) this.title = this.getAttribute('data-emh-label');
        else this.removeAttribute('title');
    });
    if (store) {
        try { localStorage.setItem(EMH_SIDEBAR_KEY, collapsed ? 'collapsed' : 'expanded'); } catch (e) {}
    }
    // Plots and calendars follow the new width once the sidebar has moved
    if (changed)
        setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 350);
}

function emhToggleSidebar() {
    emhSetSidebar(!emhSidebarCollapsed(), true);
}

$(function () {
    var sections = $('#sidebar-sections');
    sections.find('.nav-link:not([title])').each(function () {
        this.setAttribute('data-emh-label', $(this).text().trim());
    });
    emhSetSidebar(emhSidebarCollapsed(), false);
    // A group (Reports...) clicked in the collapsed sidebar: expand it, and
    // open the group (if it is already open, keep it so)
    sections.on('click', '.nav-link[data-toggle="collapse"]', function (e) {
        if (!emhSidebarCollapsed() || window.innerWidth < 992) return;
        emhSetSidebar(false, true);
        if ($($(this).attr('data-target')).hasClass('show')) {
            e.preventDefault();
            e.stopPropagation();
        }
    });
});
