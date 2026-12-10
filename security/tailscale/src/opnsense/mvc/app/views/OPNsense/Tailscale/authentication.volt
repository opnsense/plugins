<script type="text/javascript">
    $( document ).ready(function() {
        mapDataToFormUI({'frmAuthentication':"/api/tailscale/authentication/get"}).done(function(data) {
            updateServiceControlUI('tailscale');
        });

        function showLoginResult(data) {
            const result = $('#tailscaleLoginResult').empty();
            result.text(data.status_msg || '');
            if (data.auth_url) {
                try {
                    // The core UI response escapes ampersands in AJAX strings.
                    const url = new URL(data.auth_url.replace(/&amp;/g, '&'));
                    if (url.protocol === 'https:' && !url.username && !url.password) {
                        result.append($('<div>').append($('<a>').attr({
                            href: url.href,
                            target: '_blank',
                            rel: 'noopener noreferrer'
                        }).text({{ lang._('Open the login URL')|json_encode() }})));
                    }
                } catch (error) {
                    // Leave the status message visible if the browser rejects the URL.
                }
            }
            result.show();
        }

        $("#loginAct").SimpleActionButton({
            onPreAction: function() {
                $('#tailscaleLoginResult').empty().hide();
                const dfObj = new $.Deferred();
                saveFormToEndpoint("/api/tailscale/authentication/set", 'frmAuthentication', function () { dfObj.resolve(); }, true, function () { dfObj.reject(); });
                return dfObj;
            },
            onAction: function(data, status) {
                if (data && data.status === 'ok') {
                    showLoginResult(data);
                }
                updateServiceControlUI('tailscale');
            }
        });

        $('#loginStatusAct').on('click', function() {
            const button = $(this).prop('disabled', true);
            $.getJSON('/api/tailscale/authentication/login_status').done(showLoginResult).fail(function() {
                showLoginResult({status_msg: {{ lang._('Unable to check Tailscale login.')|json_encode() }}});
            }).always(function() {
                button.prop('disabled', false);
            });
        });
    });
</script>
<div class="content-box">
    {{ partial("layout_partials/base_form",['fields':authenticationForm,'id':'frmAuthentication']) }}
</div>
<section class="page-content-main">
    <div class="content-box">
        <div class="col-md-12">
            <br/>
            <p>{{ lang._('Enable Tailscale and click Apply in Settings before requesting login here.') }}</p>
            <div id="tailscaleLoginResult" class="alert alert-info" style="display: none" role="status"></div>
            <button class="btn btn-primary" id="loginAct"
                    data-endpoint='/api/tailscale/authentication/login'
                    data-label="{{ lang._('Save and Log In') }}"
                    data-error-title="{{ lang._('Error requesting Tailscale login') }}"
                    type="button"
            ></button>
            <button class="btn btn-default" id="loginStatusAct" type="button">{{ lang._('Check Login Status') }}</button>
            <br/><br/>
        </div>
    </div>
</section>
